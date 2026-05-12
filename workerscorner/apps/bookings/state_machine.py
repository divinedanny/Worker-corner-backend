"""
Centralized Booking State Machine for WorkersCorner.

Handles all booking state transitions with validation and side effects.
Each transition method enforces RBAC, validates the current state,
and triggers appropriate notifications and payment operations.
"""

import logging
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.services.models import Review
from apps.users.models import Notification, NotificationType

from .exceptions import BookingError, InvalidTransitionError, PermissionError
from .models import BookingStatus

logger = logging.getLogger(__name__)


def _create_notification(user, title: str, message: str,
                         notification_type: str = NotificationType.BOOKING) -> None:
    """Helper to create a notification."""
    try:
        Notification.create_notification(user, title, message, notification_type)
    except Exception as e:
        logger.error(f"Failed to create notification for user {user.id}: {e}")


class BookingStateMachine:
    """
    Handle all booking state transitions with validation and side effects.

    All methods are static and operate on a booking instance.
    They enforce state validity, permissions, and trigger side effects
    like notifications and payment operations.
    """

    @staticmethod
    def accept(booking, worker):
        """
        Worker accepts the booking.

        Transition: PENDING_ACCEPTANCE -> ACCEPTED_AWAITING_PAYMENT
        """
        if not booking.can_transition_to('ACCEPTED_AWAITING_PAYMENT'):
            raise InvalidTransitionError(
                f"Cannot accept booking from {booking.status} state."
            )
        if str(booking.worker.id) != str(worker.id):
            raise PermissionError("Only assigned worker can accept this booking.")

        booking.status = BookingStatus.ACCEPTED_AWAITING_PAYMENT
        booking.save()

        _create_notification(
            booking.customer,
            'Booking Accepted',
            f'{worker.full_name} has accepted your booking! Please complete payment to proceed.'
        )
        logger.info(f"Booking {booking.id} accepted by worker {worker.id}")
        return booking

    @staticmethod
    def mark_paid(booking, payment_intent_id: str):
        """
        Customer payment confirmed via Stripe.

        Transition: ACCEPTED_AWAITING_PAYMENT -> PAID
        """
        if not booking.can_transition_to('PAID'):
            raise InvalidTransitionError(
                f"Cannot mark paid from {booking.status} state."
            )

        booking.status = BookingStatus.PAID
        booking.stripe_payment_intent_id = payment_intent_id
        booking.save()

        _create_notification(
            booking.worker,
            'Payment Received',
            f'Payment of ${booking.total_amount} received! You can start the job.'
        )
        logger.info(f"Booking {booking.id} marked as PAID with intent {payment_intent_id}")
        return booking

    @staticmethod
    def start_movement(booking, worker):
        """
        Worker marks as on the move.

        Transition: PAID -> ON_THE_MOVE
        """
        if not booking.can_transition_to('ON_THE_MOVE'):
            raise InvalidTransitionError(
                f"Cannot start movement from {booking.status} state."
            )
        if str(booking.worker.id) != str(worker.id):
            raise PermissionError("Only assigned worker can update this booking.")

        booking.status = BookingStatus.ON_THE_MOVE
        booking.started_at = timezone.now()
        booking.save()

        _create_notification(
            booking.customer,
            'Worker On The Way',
            f'{worker.full_name} is on the way to your location!'
        )
        logger.info(f"Booking {booking.id} status updated to ON_THE_MOVE")
        return booking

    @staticmethod
    def mark_arrived(booking, worker):
        """
        Worker marks as arrived.

        Transition: ON_THE_MOVE -> ARRIVED
        """
        if not booking.can_transition_to('ARRIVED'):
            raise InvalidTransitionError(
                f"Cannot mark arrived from {booking.status} state."
            )
        if str(booking.worker.id) != str(worker.id):
            raise PermissionError("Only assigned worker can update this booking.")

        booking.status = BookingStatus.ARRIVED
        booking.arrived_at = timezone.now()
        booking.save()

        _create_notification(
            booking.customer,
            'Worker Arrived',
            f'{worker.full_name} has arrived at your location!'
        )
        logger.info(f"Booking {booking.id} status updated to ARRIVED")
        return booking

    @staticmethod
    def confirm_worker(booking, worker, notes: str = ''):
        """
        Worker confirms job completion.

        Transition: ARRIVED -> COMPLETED_WORKER (or FINALIZED if customer already confirmed)
        """
        if not booking.can_transition_to('COMPLETED_WORKER'):
            raise InvalidTransitionError(
                f"Cannot confirm completion from {booking.status} state."
            )
        if str(booking.worker.id) != str(worker.id):
            raise PermissionError("Only assigned worker can confirm completion.")

        with transaction.atomic():
            booking.worker_confirmation_notes = notes
            booking.worker_confirmed_at = timezone.now()

            # Check if customer also already confirmed
            if booking.customer_confirmed_at:
                booking.status = BookingStatus.FINALIZED
                booking.completed_at = timezone.now()
                booking.finalized_at = timezone.now()
                booking.save()
                BookingStateMachine._finalize(booking)
                logger.info(f"Booking {booking.id} finalized after worker confirmation")
            else:
                booking.status = BookingStatus.COMPLETED_WORKER
                booking.save()
                _create_notification(
                    booking.customer,
                    'Worker Confirmed Completion',
                    f'{worker.full_name} marked the job as complete. Please confirm to finalize.'
                )
                logger.info(f"Booking {booking.id} confirmed by worker, awaiting customer")

        return booking

    @staticmethod
    def confirm_customer(booking, customer, rating: int = None, review: str = '',
                         tip: Decimal = Decimal('0.00')):
        """
        Customer confirms job completion.

        Transition: COMPLETED_WORKER -> FINALIZED (or COMPLETED_CUSTOMER if worker not yet confirmed)
        """
        if str(booking.customer.id) != str(customer.id):
            raise PermissionError("Only booking customer can confirm completion.")

        if not booking.can_transition_to('COMPLETED_CUSTOMER'):
            raise InvalidTransitionError(
                f"Cannot confirm from {booking.status} state."
            )

        with transaction.atomic():
            booking.customer_confirmed_at = timezone.now()
            booking.customer_confirmation_notes = review

            if rating:
                booking.customer_rating = rating
                booking.customer_review = review

            if tip and tip > 0:
                booking.customer_tip = tip

            booking.save()

            # Create review if rating provided
            if rating:
                Review.objects.create(
                    booking=booking,
                    reviewer=customer,
                    reviewee=booking.worker,
                    rating=rating,
                    comment=review
                )
                logger.info(f"Review created for booking {booking.id}: {rating} stars")

            # Check if worker also already confirmed
            if booking.worker_confirmed_at:
                booking.status = BookingStatus.FINALIZED
                booking.completed_at = timezone.now()
                booking.finalized_at = timezone.now()
                booking.save()
                BookingStateMachine._finalize(booking)
                logger.info(f"Booking {booking.id} finalized after customer confirmation")
            else:
                booking.status = BookingStatus.COMPLETED_CUSTOMER
                booking.save()
                _create_notification(
                    booking.worker,
                    'Customer Confirmed Completion',
                    f'{customer.full_name} confirmed the job is complete. Please confirm to finalize.'
                )
                logger.info(f"Booking {booking.id} confirmed by customer, awaiting worker")

        return booking

    @staticmethod
    def _finalize(booking):
        """
        Internal: Release escrow payment to worker.

        Called automatically when both parties have confirmed.
        """
        # Trigger Stripe Connect transfer in background
        try:
            from apps.payments.stripe_client import release_escrow
            release_escrow(booking)
            logger.info(f"Escrow released for booking {booking.id}")
        except Exception as e:
            logger.error(f"Escrow release failed for booking {booking.id}: {e}")
            # Don't block finalization if Stripe fails - it can be retried

        # Update worker earnings (store in user profile or separate ledger)
        try:
            booking.worker.earnings_balance = Decimal(
                getattr(booking.worker, 'earnings_balance', 0)
            ) + booking.payout_amount
            booking.worker.save()
        except Exception as e:
            logger.error(f"Failed to update worker earnings for booking {booking.id}: {e}")

        _create_notification(
            booking.customer,
            'Job Completed',
            f'Your booking has been completed! Payment of ${booking.total_amount} has been released to {booking.worker.full_name}.'
        )
        _create_notification(
            booking.worker,
            'Payment Released',
            f'Payment of ${booking.payout_amount} has been released for booking completion!'
        )

        return booking

    @staticmethod
    def cancel(booking, cancelled_by, reason: str = ''):
        """
        Cancel booking with fee calculation.

        Applies cancellation fee rules:
        - 50% fee if customer cancels within 60 min of worker starting (ON_THE_MOVE)
        - No fee if worker cancels
        - No fee if cancelled before ON_THE_MOVE status
        """
        from .fees import calculate_cancellation_fee

        if not booking.can_cancel:
            raise InvalidTransitionError(
                f"Cannot cancel booking in {booking.status} state."
            )

        is_customer = str(booking.customer.id) == str(cancelled_by.id)
        is_worker = str(booking.worker.id) == str(cancelled_by.id)

        if not (is_customer or is_worker):
            raise PermissionError("Only customer or worker can cancel this booking.")

        fee = calculate_cancellation_fee(booking, cancelled_by)

        with transaction.atomic():
            booking.status = BookingStatus.CANCELLED
            booking.cancellation_fee = fee
            booking.cancellation_reason = reason
            booking.cancelled_by = cancelled_by
            booking.cancelled_at = timezone.now()
            booking.save()

            # Process refund logic
            if fee > 0:
                refund_amount = booking.total_amount - fee
                # Apply fee to outstanding balance
                booking.customer.outstanding_balance += fee
                booking.customer.save()
                logger.info(
                    f"Cancellation fee ${fee} added to customer {booking.customer.id} balance"
                )
            else:
                refund_amount = booking.total_amount

            # Process Stripe refund in background if payment was made
            if booking.stripe_payment_intent_id:
                try:
                    from apps.payments.stripe_client import process_refund
                    process_refund(booking, refund_amount)
                    logger.info(f"Refund of ${refund_amount} processed for booking {booking.id}")
                except Exception as e:
                    logger.error(f"Refund failed for booking {booking.id}: {e}")

            _create_notification(
                booking.customer,
                'Booking Cancelled',
                f'Your booking has been cancelled. Refund: ${refund_amount}' +
                (f' Cancellation fee: ${fee} added to outstanding balance.' if fee > 0 else '')
            )
            _create_notification(
                booking.worker,
                'Booking Cancelled',
                f'A booking has been cancelled by {cancelled_by.full_name}.'
            )

        return booking

    @staticmethod
    def dispute(booking, disputed_by, reason: str = ''):
        """
        Mark booking as disputed.

        Transition: COMPLETED_WORKER/COMPLETED_CUSTOMER -> DISPUTED
        """
        if booking.status not in (BookingStatus.COMPLETED_WORKER, BookingStatus.COMPLETED_CUSTOMER):
            raise InvalidTransitionError(
                f"Cannot dispute booking in {booking.status} state."
            )

        is_customer = str(booking.customer.id) == str(disputed_by.id)
        is_worker = str(booking.worker.id) == str(disputed_by.id)

        if not (is_customer or is_worker):
            raise PermissionError("Only involved parties can dispute a booking.")

        booking.status = BookingStatus.DISPUTED
        booking.save()

        _create_notification(
            booking.customer,
            'Booking Disputed',
            f'This booking has been marked as disputed. Reason: {reason}'
        )
        _create_notification(
            booking.worker,
            'Booking Disputed',
            f'This booking has been marked as disputed. Reason: {reason}'
        )
        logger.info(f"Booking {booking.id} marked as DISPUTED by {disputed_by.id}")
        return booking
