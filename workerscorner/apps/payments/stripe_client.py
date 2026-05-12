"""
Stripe Escrow Client for WorkersCorner.

Handles Stripe PaymentIntent operations with manual capture (escrow pattern):
- Create PaymentIntent: Authorizes funds but doesn't capture (holds in escrow)
- Capture Payment: Captures authorized funds when job is finalized
- Release to Worker: Transfers worker's share via Stripe Connect
- Process Refund: Refunds customer on cancellation

All amounts are in cents for Stripe API, dollars for our models.
"""

import logging
from decimal import Decimal

import stripe
from django.conf import settings
from django.utils import timezone

from apps.bookings.models import BookingStatus

from .models import Payout, Transaction, TransactionStatus, TransactionType

logger = logging.getLogger(__name__)

stripe.api_key = settings.STRIPE_SECRET_KEY


class PaymentError(Exception):
    """Raised when a payment operation fails."""
    pass


class StripeEscrow:
    """
    Handle Stripe PaymentIntent with manual capture (escrow pattern).

    Funds are authorized at booking payment but not captured.
    On finalization, payment is captured and worker's share transferred.
    On cancellation, funds are released back to customer.
    """

    @staticmethod
    def create_payment_intent(booking, payment_method_id: str = None):
        """
        Create a PaymentIntent with manual capture.

        Funds are authorized but not captured (held in escrow).

        Args:
            booking: The Booking instance to create payment for
            payment_method_id: Optional Stripe PaymentMethod ID

        Returns:
            dict with client_secret, payment_intent_id, amount, status
        """
        try:
            params = {
                'amount': int(booking.total_amount * 100),  # Convert to cents
                'currency': settings.STRIPE_CURRENCY.lower(),
                'capture_method': 'manual',  # Hold in escrow
                'metadata': {
                    'booking_id': str(booking.id),
                    'customer_id': str(booking.customer.id),
                    'worker_id': str(booking.worker.id),
                    'service_id': str(booking.service.id),
                },
            }

            if payment_method_id:
                params['payment_method'] = payment_method_id
                params['confirmation_method'] = 'manual'
                params['confirm'] = True
            else:
                params['automatic_payment_methods'] = {'enabled': True}

            intent = stripe.PaymentIntent.create(**params)

            # Create transaction record
            Transaction.objects.create(
                booking=booking,
                user=booking.customer,
                stripe_payment_intent_id=intent.id,
                transaction_type=TransactionType.ESCROW_HOLD,
                status=TransactionStatus.PENDING,
                amount=booking.total_amount,
                description=f'Escrow hold for booking {booking.id}',
                metadata={
                    'stripe_status': intent.status,
                    'capture_method': 'manual',
                },
            )

            logger.info(f"PaymentIntent {intent.id} created for booking {booking.id}")

            return {
                'client_secret': intent.client_secret,
                'payment_intent_id': intent.id,
                'status': intent.status,
                'amount': booking.total_amount,
                'currency': settings.STRIPE_CURRENCY.upper(),
            }

        except stripe.error.StripeError as e:
            logger.error(f"Stripe error creating PaymentIntent: {e}")
            raise PaymentError(f"Stripe error: {e.user_message or str(e)}")

    @staticmethod
    def capture_payment(booking):
        """
        Capture the authorized payment when job is finalized.

        Args:
            booking: Booking with stripe_payment_intent_id set

        Returns:
            stripe.PaymentIntent object
        """
        if not booking.stripe_payment_intent_id:
            raise PaymentError("No payment intent for this booking")

        try:
            intent = stripe.PaymentIntent.capture(booking.stripe_payment_intent_id)

            # Update transaction status
            Transaction.objects.filter(
                stripe_payment_intent_id=booking.stripe_payment_intent_id,
                transaction_type=TransactionType.ESCROW_HOLD,
            ).update(
                status=TransactionStatus.COMPLETED,
                description=f'Escrow captured for booking {booking.id}',
            )

            # Create capture transaction record
            Transaction.objects.create(
                booking=booking,
                user=booking.customer,
                stripe_payment_intent_id=intent.id,
                transaction_type=TransactionType.ESCROW_RELEASE,
                status=TransactionStatus.COMPLETED,
                amount=booking.total_amount,
                description=f'Payment captured for finalized booking {booking.id}',
            )

            logger.info(f"PaymentIntent {intent.id} captured for booking {booking.id}")
            return intent

        except stripe.error.StripeError as e:
            logger.error(f"Stripe capture error: {e}")
            raise PaymentError(f"Capture failed: {e.user_message or str(e)}")

    @staticmethod
    def release_to_worker(booking):
        """
        After capturing, transfer worker's share via Stripe Connect.

        Platform keeps the 10% fee. Worker receives 90% of subtotal.

        Args:
            booking: Finalized booking with payout_amount set

        Returns:
            dict with status and transfer_id (or manual_payout_queued)
        """
        if not booking.payout_amount or booking.payout_amount <= 0:
            return {'status': 'no_payout', 'reason': 'zero_payout_amount'}

        # Check if worker has a Stripe Connect account
        worker_stripe_account = getattr(booking.worker, 'stripe_connect_account_id', None)

        if not worker_stripe_account:
            # Worker doesn't have Connect account - queue for manual payout
            logger.warning(
                f"Worker {booking.worker.id} has no Stripe Connect account. "
                f"Queuing manual payout for booking {booking.id}"
            )

            # Create pending payout record
            Payout.objects.create(
                recipient=booking.worker,
                amount=booking.payout_amount,
                status=TransactionStatus.PENDING,
                period_start=booking.created_at,
                period_end=timezone.now(),
                description=f'Manual payout for booking {booking.id}',
            )

            return {'status': 'manual_payout_queued', 'payout_amount': str(booking.payout_amount)}

        try:
            transfer = stripe.Transfer.create(
                amount=int(booking.payout_amount * 100),
                currency=settings.STRIPE_CURRENCY.lower(),
                destination=worker_stripe_account,
                transfer_group=str(booking.id),
                metadata={
                    'booking_id': str(booking.id),
                    'worker_id': str(booking.worker.id),
                },
            )

            # Create payout transaction record
            Payout.objects.create(
                recipient=booking.worker,
                stripe_transfer_id=transfer.id,
                amount=booking.payout_amount,
                status=TransactionStatus.COMPLETED,
                period_start=booking.created_at,
                period_end=timezone.now(),
                description=f'Payout for booking {booking.id}',
                completed_at=timezone.now(),
            )

            # Create platform fee transaction
            if booking.platform_fee > 0:
                Transaction.objects.create(
                    booking=booking,
                    user=booking.worker,
                    stripe_payment_intent_id=transfer.id,
                    transaction_type=TransactionType.SETTLEMENT,
                    status=TransactionStatus.COMPLETED,
                    amount=booking.platform_fee,
                    description=f'Platform fee for booking {booking.id}',
                )

            logger.info(
                f"Transfer {transfer.id} created for booking {booking.id} "
                f"to worker {booking.worker.id}"
            )

            return {'status': 'transferred', 'transfer_id': transfer.id}

        except stripe.error.StripeError as e:
            logger.error(f"Stripe transfer error: {e}")
            raise PaymentError(f"Transfer failed: {e.user_message or str(e)}")

    @staticmethod
    def process_refund(booking, amount: Decimal = None):
        """
        Refund customer (partial or full).

        Args:
            booking: Booking to refund
            amount: Amount to refund (defaults to total_amount)

        Returns:
            dict with status and refund details
        """
        if not booking.stripe_payment_intent_id:
            logger.info(f"No payment intent for booking {booking.id}, nothing to refund")
            return {'status': 'no_payment_to_refund'}

        if amount is None:
            amount = booking.total_amount

        try:
            intent = stripe.PaymentIntent.retrieve(booking.stripe_payment_intent_id)

            if intent.status == 'succeeded':
                # Payment was captured - create a refund
                refund = stripe.Refund.create(
                    payment_intent=booking.stripe_payment_intent_id,
                    amount=int(amount * 100),
                    metadata={
                        'booking_id': str(booking.id),
                        'reason': booking.cancellation_reason or 'cancellation',
                    },
                )

                Transaction.objects.create(
                    booking=booking,
                    user=booking.customer,
                    stripe_payment_intent_id=booking.stripe_payment_intent_id,
                    transaction_type=TransactionType.REFUND,
                    status=TransactionStatus.COMPLETED,
                    amount=amount,
                    description=f'Refund of ${amount} for booking {booking.id}',
                )

                logger.info(f"Refund {refund.id} of ${amount} for booking {booking.id}")
                return {'status': 'refunded', 'refund_id': refund.id, 'amount': str(amount)}

            elif intent.status == 'requires_capture':
                # Payment not yet captured - cancel the authorization
                stripe.PaymentIntent.cancel(booking.stripe_payment_intent_id)

                Transaction.objects.create(
                    booking=booking,
                    user=booking.customer,
                    stripe_payment_intent_id=booking.stripe_payment_intent_id,
                    transaction_type=TransactionType.REFUND,
                    status=TransactionStatus.COMPLETED,
                    amount=amount,
                    description=f'Authorization cancelled for booking {booking.id}',
                )

                logger.info(f"Authorization cancelled for booking {booking.id}")
                return {'status': 'cancelled', 'amount': str(amount)}

            else:
                logger.warning(
                    f"Unexpected PaymentIntent status {intent.status} "
                    f"for booking {booking.id}"
                )
                return {'status': 'no_action_needed', 'intent_status': intent.status}

        except stripe.error.StripeError as e:
            logger.error(f"Stripe refund error: {e}")
            raise PaymentError(f"Refund failed: {e.user_message or str(e)}")

    @staticmethod
    def settle_debt(user, payment_method_id: str, amount: Decimal):
        """
        Process a debt settlement payment.

        Args:
            user: User with outstanding balance
            payment_method_id: Stripe PaymentMethod ID
            amount: Amount to charge

        Returns:
            dict with payment_intent_id, status, amount
        """
        try:
            intent = stripe.PaymentIntent.create(
                amount=int(amount * 100),
                currency=settings.STRIPE_CURRENCY.lower(),
                payment_method=payment_method_id,
                confirmation_method='manual',
                confirm=True,
                capture_method='automatic',
                metadata={
                    'user_id': str(user.id),
                    'type': 'debt_settlement',
                    'amount': str(amount),
                },
            )

            Transaction.objects.create(
                user=user,
                stripe_payment_intent_id=intent.id,
                transaction_type=TransactionType.DEBT_PAYMENT,
                status=TransactionStatus.COMPLETED,
                amount=amount,
                description=f'Debt settlement for {user.email}',
            )

            logger.info(f"Debt settlement of ${amount} processed for user {user.id}")

            return {
                'payment_intent_id': intent.id,
                'status': intent.status,
                'amount': str(amount),
            }

        except stripe.error.StripeError as e:
            logger.error(f"Stripe debt settlement error: {e}")
            raise PaymentError(f"Payment failed: {e.user_message or str(e)}")


def release_escrow(booking):
    """
    Release escrowed funds to worker.

    Convenience function: captures payment then transfers to worker.

    Args:
        booking: Finalized booking

    Returns:
        dict with capture and transfer results
    """
    capture_result = StripeEscrow.capture_payment(booking)
    transfer_result = StripeEscrow.release_to_worker(booking)
    return {
        'capture': {'payment_intent_id': capture_result.id, 'status': capture_result.status},
        'transfer': transfer_result,
    }


def process_refund(booking, amount: Decimal = None):
    """
    Process refund to customer.

    Convenience function for StripeEscrow.process_refund.

    Args:
        booking: Booking to refund
        amount: Refund amount (default: total_amount)

    Returns:
        dict with refund status
    """
    return StripeEscrow.process_refund(booking, amount)
