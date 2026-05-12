"""
Celery tasks for the Payments app.

Handles background payment operations:
- Escrow release on booking finalization
- Stripe refund processing
- Cleanup of pending bookings awaiting payment
- Payout processing retries
"""

import logging

from celery import shared_task
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3)
def process_escrow_release(self, booking_id):
    """
    Release escrow in background.

    Called when both parties confirm job completion.
    Retries up to 3 times with 60-second countdown.
    """
    from apps.bookings.models import Booking
    from .stripe_client import PaymentError, release_escrow

    try:
        booking = Booking.objects.select_related('customer', 'worker', 'service').get(
            id=booking_id
        )
        result = release_escrow(booking)
        logger.info(f"Escrow released for booking {booking_id}: {result}")
        return result
    except Booking.DoesNotExist:
        logger.error(f"Booking {booking_id} not found for escrow release")
        return {'status': 'error', 'reason': 'booking_not_found'}
    except PaymentError as exc:
        logger.warning(f"Escrow release failed for booking {booking_id}, retrying: {exc}")
        raise self.retry(exc=exc, countdown=60)
    except Exception as exc:
        logger.error(f"Unexpected error releasing escrow for booking {booking_id}: {exc}")
        raise self.retry(exc=exc, countdown=60)


@shared_task(bind=True, max_retries=3)
def process_stripe_refund(self, booking_id, amount=None):
    """
    Process refund in background.

    Called when a booking is cancelled.
    Retries up to 3 times with 60-second countdown.
    """
    from decimal import Decimal

    from apps.bookings.models import Booking
    from .stripe_client import PaymentError, process_refund

    try:
        booking = Booking.objects.select_related('customer', 'worker', 'service').get(
            id=booking_id
        )
        refund_amount = Decimal(amount) if amount else None
        result = process_refund(booking, refund_amount)
        logger.info(f"Refund processed for booking {booking_id}: {result}")
        return result
    except Booking.DoesNotExist:
        logger.error(f"Booking {booking_id} not found for refund")
        return {'status': 'error', 'reason': 'booking_not_found'}
    except PaymentError as exc:
        logger.warning(f"Refund failed for booking {booking_id}, retrying: {exc}")
        raise self.retry(exc=exc, countdown=60)
    except Exception as exc:
        logger.error(f"Unexpected error processing refund for booking {booking_id}: {exc}")
        raise self.retry(exc=exc, countdown=60)


@shared_task
def cleanup_pending_bookings():
    """
    Auto-cancel bookings pending payment for > 24 hours.

    Runs as a scheduled Celery beat task.
    """
    from datetime import timedelta

    from apps.bookings.models import Booking, BookingStatus

    cutoff = timezone.now() - timedelta(hours=24)
    pending = Booking.objects.filter(
        status=BookingStatus.ACCEPTED_AWAITING_PAYMENT,
        updated_at__lt=cutoff,
    )

    cancelled_count = 0
    for booking in pending:
        try:
            with transaction.atomic():
                booking.status = BookingStatus.CANCELLED
                booking.cancellation_reason = (
                    'Auto-cancelled: payment not received within 24 hours'
                )
                booking.cancelled_at = timezone.now()
                booking.save()
                cancelled_count += 1

                logger.info(
                    f"Auto-cancelled booking {booking.id}: payment not received "
                    f"within 24 hours"
                )
        except Exception as e:
            logger.error(f"Failed to auto-cancel booking {booking.id}: {e}")

    if cancelled_count > 0:
        logger.info(f"Auto-cancelled {cancelled_count} pending bookings")

    return f"Auto-cancelled {cancelled_count} pending bookings"


@shared_task
def process_pending_payouts():
    """
    Process payouts that are pending and have a Stripe Connect account.

    Runs as a scheduled task to retry failed payouts.
    """
    from .models import Payout, TransactionStatus
    from .stripe_client import PaymentError, StripeEscrow

    pending = Payout.objects.filter(
        status=TransactionStatus.PENDING,
    ).select_related('recipient')

    processed = 0
    for payout in pending:
        account_id = getattr(payout.recipient, 'stripe_connect_account_id', None)
        if not account_id:
            continue

        try:
            import stripe
            from django.conf import settings

            stripe.api_key = settings.STRIPE_SECRET_KEY
            transfer = stripe.Transfer.create(
                amount=int(payout.amount * 100),
                currency=payout.currency.lower(),
                destination=account_id,
                metadata={'payout_id': str(payout.id)},
            )
            payout.stripe_transfer_id = transfer.id
            payout.status = TransactionStatus.COMPLETED
            payout.completed_at = timezone.now()
            payout.save()
            processed += 1
            logger.info(f"Payout {payout.id} processed via Stripe Connect")
        except PaymentError as e:
            logger.error(f"Failed to process payout {payout.id}: {e}")

    return f"Processed {processed} pending payouts"
