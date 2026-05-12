"""
Cancellation Fee Cron Jobs for WorkersCorner.

Celery beat scheduled tasks that run at regular intervals to:
1. Process cancellation fees for bookings cancelled while ON_THE_MOVE
2. Auto-cancel bookings pending payment for > 24 hours
3. Alert admin about escrow holds aging beyond 7 days

All tasks are idempotent and use database transactions for safety.
"""

import logging
from datetime import timedelta
from decimal import Decimal

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from apps.users.notifications import PushNotificationService

from .models import Booking, BookingStatus
from .stripe_client import StripeEscrow

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def process_cancellation_fees(self):
    """
    Run every minute. Check for bookings that:
    1. Were cancelled while ON_THE_MOVE or later
    2. Within 60 minutes of ON_THE_MOVE start (started_at)
    3. Have cancellation_fee > 0 not yet reflected in customer's balance

    Idempotent: Only processes bookings where the fee hasn't been added
    to the customer's outstanding_balance yet.
    """
    now = timezone.now()
    cutoff = now - timedelta(minutes=60)

    # Find cancelled bookings with fees that haven't been applied to balance
    bookings = Booking.objects.select_related('customer', 'worker').filter(
        status=BookingStatus.CANCELLED,
        cancellation_fee__gt=Decimal('0.00'),
        started_at__gte=cutoff,
        started_at__isnull=False,
    )

    processed = 0
    for booking in bookings:
        try:
            with transaction.atomic():
                # Lock the booking row for atomicity
                locked_booking = Booking.objects.select_for_update().get(
                    pk=booking.pk
                )

                customer = locked_booking.customer
                fee = locked_booking.cancellation_fee

                # Idempotency check: skip if fee already in outstanding_balance
                # This handles re-runs safely
                if customer.outstanding_balance >= fee:
                    logger.info(
                        f"Booking {locked_booking.id}: cancellation fee "
                        f"already applied to customer balance"
                    )
                    continue

                # Apply fee to customer's outstanding balance
                customer.outstanding_balance += fee
                customer.save(update_fields=['outstanding_balance'])

                # Process partial refund (total - fee)
                refund_amount = locked_booking.total_amount - fee
                if refund_amount > 0:
                    StripeEscrow.process_refund(locked_booking, refund_amount)

                processed += 1
                logger.info(
                    f"Processed cancellation fee for booking {locked_booking.id}: "
                    f"fee={fee}, refund={refund_amount}, customer={customer.id}"
                )

        except Exception as exc:
            logger.error(
                f"Failed to process cancellation fee for booking {booking.id}: {exc}"
            )
            raise self.retry(exc=exc, countdown=60)

    return f"Processed {processed} cancellation fees"


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def auto_cancel_pending_bookings(self):
    """
    Run every hour. Auto-cancel bookings that have been
    ACCEPTED_AWAITING_PAYMENT for > 24 hours without payment.

    Idempotent: Only transitions bookings that are still in
    ACCEPTED_AWAITING_PAYMENT status.
    """
    cutoff = timezone.now() - timedelta(hours=24)

    pending = Booking.objects.select_related('customer', 'worker').filter(
        status=BookingStatus.ACCEPTED_AWAITING_PAYMENT,
        updated_at__lt=cutoff,
    )

    cancelled = 0
    for booking in pending:
        try:
            with transaction.atomic():
                # Lock row to prevent race conditions
                locked_booking = Booking.objects.select_for_update().get(
                    pk=booking.pk
                )

                # Double-check status hasn't changed
                if locked_booking.status != BookingStatus.ACCEPTED_AWAITING_PAYMENT:
                    continue

                locked_booking.status = BookingStatus.CANCELLED
                locked_booking.cancellation_reason = (
                    'Auto-cancelled: payment not received within 24 hours'
                )
                locked_booking.cancelled_at = timezone.now()
                locked_booking.save()

                # Notify both parties
                try:
                    service = PushNotificationService()
                    service.send_to_user(
                        locked_booking.customer,
                        'Booking Cancelled',
                        f'Booking #{str(locked_booking.id)[:8]} was auto-cancelled '
                        f'due to non-payment.',
                        {
                            'type': 'BOOKING_CANCELLED',
                            'bookingId': str(locked_booking.id),
                        }
                    )
                    service.send_to_user(
                        locked_booking.worker,
                        'Booking Cancelled',
                        f'Booking #{str(locked_booking.id)[:8]} was auto-cancelled '
                        f'- customer did not pay within 24 hours.',
                        {
                            'type': 'BOOKING_CANCELLED',
                            'bookingId': str(locked_booking.id),
                        }
                    )
                except Exception as notify_exc:
                    logger.warning(
                        f"Failed to send cancellation notifications for "
                        f"booking {locked_booking.id}: {notify_exc}"
                    )

                cancelled += 1
                logger.info(f"Auto-cancelled booking {locked_booking.id}")

        except Exception as exc:
            logger.error(f"Failed to auto-cancel booking {booking.id}: {exc}")
            raise self.retry(exc=exc, countdown=60)

    return f"Auto-cancelled {cancelled} pending bookings"


@shared_task
def escrow_aging_alert():
    """
    Run daily. Alert admin about escrow holds > 7 days old.
    These may be disputed or stuck bookings.

    Idempotent: Sends notification but doesn't modify booking state.
    """
    cutoff = timezone.now() - timedelta(days=7)

    aging_bookings = Booking.objects.filter(
        status__in=[
            BookingStatus.PAID,
            BookingStatus.ON_THE_MOVE,
            BookingStatus.ARRIVED,
        ],
        updated_at__lt=cutoff,
    )

    count = aging_bookings.count()
    if count > 0:
        try:
            service = PushNotificationService()

            # Notify admin
            from apps.users.models import User
            admin = User.objects.filter(role='ADMIN').first()
            if admin:
                service.send_to_user(
                    admin,
                    'Escrow Aging Alert',
                    f'{count} bookings have escrow holds > 7 days.',
                    {'type': 'ESCROW_AGING', 'count': str(count)}
                )
                logger.info(f"Sent escrow aging alert to admin {admin.id}: {count} bookings")
            else:
                logger.warning("No admin user found to send escrow aging alert")
        except Exception as exc:
            logger.error(f"Failed to send escrow aging alert: {exc}")

    return f"Found {count} aging escrow holds"
