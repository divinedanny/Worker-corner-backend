"""
Views for the Payments app.

Handles Stripe PaymentIntent creation for escrow,
debt settlement, earnings/payout queries, webhook processing,
and financial ledger (admin only).
"""

import logging
from decimal import Decimal

import stripe
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import permissions, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.bookings.models import Booking, BookingStatus

from .models import FinancialLedger, Payout, Transaction, TransactionStatus, TransactionType
from .serializers import (
    EarningsSummarySerializer,
    LedgerQuerySerializer,
    PaymentIntentResponseSerializer,
    PaymentIntentSerializer,
    PayoutSerializer,
    SettleDebtSerializer,
    TransactionSerializer,
)
from .stripe_client import PaymentError, StripeEscrow, process_refund, release_escrow

logger = logging.getLogger(__name__)

stripe.api_key = settings.STRIPE_SECRET_KEY


class PaymentIntentView(APIView):
    """
    POST /api/v1/payments/intent/

    Create a Stripe PaymentIntent for booking payment (escrow).
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Create a Stripe PaymentIntent for escrow.',
        request_body=PaymentIntentSerializer,
        responses={
            201: openapi.Response('PaymentIntent created', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'client_secret': openapi.Schema(type=openapi.TYPE_STRING),
                    'payment_intent_id': openapi.Schema(type=openapi.TYPE_STRING),
                    'status': openapi.Schema(type=openapi.TYPE_STRING),
                    'amount': openapi.Schema(type=openapi.TYPE_NUMBER),
                }
            )),
            400: 'Validation error',
        }
    )
    def post(self, request: Request) -> Response:
        """Create a PaymentIntent for a booking."""
        serializer = PaymentIntentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        booking_id = serializer.validated_data['booking_id']
        payment_method_id = serializer.validated_data['payment_method_id']

        try:
            booking = Booking.objects.select_related('customer', 'worker', 'service').get(
                id=booking_id,
                customer=request.user,
                status=BookingStatus.ACCEPTED_AWAITING_PAYMENT
            )
        except Booking.DoesNotExist:
            return Response(
                {'error': 'Booking not found or not awaiting payment.'},
                status=status.HTTP_404_NOT_FOUND
            )

        try:
            result = StripeEscrow.create_payment_intent(booking, payment_method_id)

            # Update booking status to PAID
            booking.status = BookingStatus.PAID
            booking.stripe_payment_intent_id = result['payment_intent_id']
            booking.save()

            return Response(result, status=status.HTTP_201_CREATED)

        except PaymentError as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )


class ConfirmPaymentView(APIView):
    """
    POST /api/v1/payments/confirm/

    Confirm payment and update booking status.
    Input: booking_id, payment_intent_id
    Validation: PaymentIntent status = succeeded
    Process: Mark booking as PAID via state machine
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Confirm payment and mark booking as PAID.',
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                'booking_id': openapi.Schema(type=openapi.TYPE_STRING, format='uuid'),
                'payment_intent_id': openapi.Schema(type=openapi.TYPE_STRING),
            },
            required=['booking_id', 'payment_intent_id']
        ),
        responses={
            200: openapi.Response('Payment confirmed', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'success': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'booking_status': openapi.Schema(type=openapi.TYPE_STRING),
                }
            )),
            400: 'Validation error',
        }
    )
    def post(self, request: Request) -> Response:
        """Confirm payment for a booking."""
        booking_id = request.data.get('booking_id')
        payment_intent_id = request.data.get('payment_intent_id')

        if not booking_id or not payment_intent_id:
            return Response(
                {'error': 'booking_id and payment_intent_id are required.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            booking = Booking.objects.select_related('customer', 'worker', 'service').get(
                id=booking_id,
                customer=request.user
            )
        except Booking.DoesNotExist:
            return Response(
                {'error': 'Booking not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        try:
            from apps.bookings.state_machine import BookingStateMachine
            BookingStateMachine.mark_paid(booking, payment_intent_id)
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

        return Response({
            'success': True,
            'booking_status': booking.status,
        }, status=status.HTTP_200_OK)


class SettleDebtView(APIView):
    """
    POST /api/v1/payments/settle-debt/

    Pay outstanding balance (e.g., cancellation fees).
    Input: payment_method_id
    Process: Charge outstanding_balance, set to 0
    Output: { success, new_balance, payment_intent_id }
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Settle outstanding balance.',
        request_body=SettleDebtSerializer,
        responses={
            200: 'Debt settled successfully',
            400: 'Validation error',
        }
    )
    def post(self, request: Request) -> Response:
        """Settle outstanding balance."""
        serializer = SettleDebtSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = request.user
        payment_method_id = serializer.validated_data['payment_method_id']
        amount = user.outstanding_balance

        if amount <= 0:
            return Response(
                {'error': 'No outstanding balance to settle.', 'new_balance': '0.00'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            result = StripeEscrow.settle_debt(user, payment_method_id, amount)

            # Clear outstanding balance
            user.outstanding_balance = Decimal('0.00')
            user.save()

            return Response({
                'success': True,
                'message': 'Debt settled successfully.',
                'amount_paid': str(amount),
                'payment_intent_id': result.get('payment_intent_id'),
                'new_balance': '0.00',
            }, status=status.HTTP_200_OK)

        except PaymentError as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )


class EarningsView(APIView):
    """
    GET /api/v1/payments/earnings/

    Get earnings summary and payout history for talent (Provider/Individual).
    Timeframe filter: daily, weekly, monthly
    Output: { total_earned, pending_payouts, completed_payouts, transactions }
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Get earnings and payouts for talent.',
        manual_parameters=[
            openapi.Parameter('timeframe', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                             enum=['daily', 'weekly', 'monthly', 'all'],
                             description='Time period filter'),
            openapi.Parameter('period_start', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                             format='date', description='Start date (YYYY-MM-DD)'),
            openapi.Parameter('period_end', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                             format='date', description='End date (YYYY-MM-DD)'),
        ],
        responses={
            200: openapi.Response('Earnings summary and payouts'),
        }
    )
    def get(self, request: Request) -> Response:
        """Get earnings summary and payouts."""
        user = request.user

        if user.role not in ('PROVIDER', 'INDIVIDUAL'):
            return Response(
                {'error': 'Only providers and individuals can view earnings.'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Parse timeframe filter
        timeframe = request.query_params.get('timeframe', 'monthly')
        now = timezone.now()

        if timeframe == 'daily':
            period_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            period_end = now
        elif timeframe == 'weekly':
            period_start = now - timezone.timedelta(days=now.weekday())
            period_start = period_start.replace(hour=0, minute=0, second=0, microsecond=0)
            period_end = now
        elif timeframe == 'monthly':
            period_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            period_end = now
        else:  # 'all' or custom range
            period_start_str = request.query_params.get('period_start')
            period_end_str = request.query_params.get('period_end')

            if period_start_str:
                from datetime import datetime
                period_start = datetime.strptime(period_start_str, '%Y-%m-%d')
                period_start = timezone.make_aware(period_start)
            else:
                period_start = now - timezone.timedelta(days=365)  # Default: last year

            if period_end_str:
                from datetime import datetime
                period_end = datetime.strptime(period_end_str, '%Y-%m-%d')
                period_end = timezone.make_aware(period_end) + timezone.timedelta(days=1)
            else:
                period_end = now

        # Get completed bookings for this user as worker
        completed_bookings = Booking.objects.select_related('service').filter(
            worker=user,
            status=BookingStatus.FINALIZED,
            finalized_at__gte=period_start,
            finalized_at__lte=period_end,
        )

        total_earned = sum(
            (b.payout_amount or Decimal('0')) for b in completed_bookings
        )
        total_tips = sum(
            (b.customer_tip or Decimal('0')) for b in completed_bookings
        )

        # Get payouts
        payouts = Payout.objects.filter(
            recipient=user,
            created_at__gte=period_start,
            created_at__lte=period_end,
        ).order_by('-created_at')

        completed_payouts = sum(
            p.amount for p in payouts if p.status == TransactionStatus.COMPLETED
        )
        pending_payouts = sum(
            p.amount for p in payouts if p.status == TransactionStatus.PENDING
        )

        # Get recent transactions
        recent_transactions = Transaction.objects.select_related('booking').filter(
            user=user,
            created_at__gte=period_start,
            created_at__lte=period_end,
        ).order_by('-created_at')[:50]

        payout_serializer = PayoutSerializer(payouts, many=True)
        transaction_serializer = TransactionSerializer(recent_transactions, many=True)

        return Response({
            'summary': {
                'total_earned': str(total_earned),
                'total_tips': str(total_tips),
                'completed_payouts': str(completed_payouts),
                'pending_payouts': str(pending_payouts),
                'currency': 'USD',
                'period_start': period_start.isoformat(),
                'period_end': period_end.isoformat(),
                'timeframe': timeframe,
                'booking_count': completed_bookings.count(),
            },
            'payouts': payout_serializer.data,
            'transactions': transaction_serializer.data,
        }, status=status.HTTP_200_OK)


class StripeWebhookView(APIView):
    """
    POST /api/v1/payments/webhook/

    Handle Stripe webhooks for payment event updates.
    Events: payment_intent.succeeded, payment_intent.payment_failed, charge.refunded
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request: Request) -> Response:
        """Process Stripe webhook events."""
        payload = request.body
        sig_header = request.META.get('HTTP_STRIPE_SIGNATURE', '')

        try:
            event = stripe.Webhook.construct_event(
                payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
            )
        except (ValueError, stripe.error.SignatureVerificationError):
            logger.warning("Invalid Stripe webhook signature")
            return Response(status=status.HTTP_400_BAD_REQUEST)

        event_type = event['type']
        logger.info(f"Stripe webhook received: {event_type}")

        try:
            if event_type == 'payment_intent.succeeded':
                self._handle_payment_success(event['data']['object'])
            elif event_type == 'payment_intent.payment_failed':
                self._handle_payment_failure(event['data']['object'])
            elif event_type == 'charge.refunded':
                self._handle_refund(event['data']['object'])
            elif event_type == 'transfer.paid':
                self._handle_transfer_paid(event['data']['object'])
        except Exception as e:
            logger.error(f"Error processing webhook {event_type}: {e}")
            # Return 200 to prevent Stripe retries for unhandled events

        return Response(status=status.HTTP_200_OK)

    def _handle_payment_success(self, payment_intent: dict) -> None:
        """Handle successful payment."""
        try:
            txn = Transaction.objects.get(
                stripe_payment_intent_id=payment_intent['id']
            )
            txn.status = TransactionStatus.COMPLETED
            txn.save()

            # Update booking if applicable
            booking_id = payment_intent.get('metadata', {}).get('booking_id')
            if booking_id:
                Booking.objects.filter(
                    id=booking_id,
                    status=BookingStatus.ACCEPTED_AWAITING_PAYMENT
                ).update(status=BookingStatus.PAID)

            logger.info(f"PaymentIntent {payment_intent['id']} marked as succeeded")
        except Transaction.DoesNotExist:
            logger.warning(f"Transaction not found for PaymentIntent {payment_intent['id']}")

    def _handle_payment_failure(self, payment_intent: dict) -> None:
        """Handle failed payment."""
        try:
            txn = Transaction.objects.get(
                stripe_payment_intent_id=payment_intent['id']
            )
            txn.status = TransactionStatus.FAILED
            txn.save()
            logger.info(f"PaymentIntent {payment_intent['id']} marked as failed")
        except Transaction.DoesNotExist:
            logger.warning(f"Transaction not found for PaymentIntent {payment_intent['id']}")

    def _handle_refund(self, charge: dict) -> None:
        """Handle refund event."""
        payment_intent_id = charge.get('payment_intent')
        if payment_intent_id:
            Transaction.objects.filter(
                stripe_payment_intent_id=payment_intent_id,
                transaction_type=TransactionType.ESCROW_HOLD,
            ).update(status=TransactionStatus.REFUNDED)
            logger.info(f"Refund processed for PaymentIntent {payment_intent_id}")

    def _handle_transfer_paid(self, transfer: dict) -> None:
        """Handle Stripe Connect transfer paid event."""
        transfer_id = transfer.get('id')
        Payout.objects.filter(stripe_transfer_id=transfer_id).update(
            status=TransactionStatus.COMPLETED,
            completed_at=timezone.now(),
        )
        logger.info(f"Transfer {transfer_id} marked as paid")


class LedgerView(APIView):
    """
    GET /api/v1/payments/ledger/

    Admin-only view of all financial transactions.
    Filters: entry_type, date range
    Output: transactions, revenue summary, platform fees collected
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Get financial ledger (Admin only).',
        manual_parameters=[
            openapi.Parameter('entry_type', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                             enum=[c[0] for c in TransactionType.choices],
                             description='Filter by transaction type'),
            openapi.Parameter('date_from', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                             format='date', description='Start date (YYYY-MM-DD)'),
            openapi.Parameter('date_to', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                             format='date', description='End date (YYYY-MM-DD)'),
            openapi.Parameter('limit', openapi.IN_QUERY, type=openapi.TYPE_INTEGER,
                             description='Number of results (default 50)'),
        ],
        responses={
            200: 'Ledger entries and revenue summary',
            403: 'Admin only',
        }
    )
    def get(self, request: Request) -> Response:
        """Get financial ledger."""
        if not request.user.is_admin:
            return Response(
                {'error': 'Admin access required.'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Parse filters
        entry_type = request.query_params.get('entry_type')
        date_from = request.query_params.get('date_from')
        date_to = request.query_params.get('date_to')
        limit = int(request.query_params.get('limit', 50))

        queryset = Transaction.objects.select_related('booking', 'user').all()

        if entry_type:
            queryset = queryset.filter(transaction_type=entry_type)

        if date_from:
            from datetime import datetime
            dt = datetime.strptime(date_from, '%Y-%m-%d')
            queryset = queryset.filter(created_at__gte=timezone.make_aware(dt))

        if date_to:
            from datetime import datetime
            dt = datetime.strptime(date_to, '%Y-%m-%d')
            queryset = queryset.filter(created_at__lte=timezone.make_aware(dt) + timezone.timedelta(days=1))

        queryset = queryset.order_by('-created_at')[:limit]

        # Revenue summary
        from django.db.models import Sum

        escrow_holds = Transaction.objects.filter(
            transaction_type=TransactionType.ESCROW_HOLD,
            status=TransactionStatus.COMPLETED,
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

        platform_fees = Transaction.objects.filter(
            transaction_type=TransactionType.SETTLEMENT,
            status=TransactionStatus.COMPLETED,
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

        total_refunds = Transaction.objects.filter(
            transaction_type=TransactionType.REFUND,
            status=TransactionStatus.COMPLETED,
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

        cancellation_fees = Transaction.objects.filter(
            transaction_type=TransactionType.CANCELLATION_FEE,
            status=TransactionStatus.COMPLETED,
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

        total_payouts = Payout.objects.filter(
            status=TransactionStatus.COMPLETED,
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

        serializer = TransactionSerializer(queryset, many=True)

        return Response({
            'summary': {
                'total_escrow_processed': str(escrow_holds),
                'total_platform_fees': str(platform_fees),
                'total_refunds': str(total_refunds),
                'total_cancellation_fees': str(cancellation_fees),
                'total_payouts': str(total_payouts),
                'net_platform_revenue': str(platform_fees),
            },
            'entries': serializer.data,
            'count': len(serializer.data),
        }, status=status.HTTP_200_OK)


class PayoutListView(APIView):
    """
    GET /api/v1/payments/payouts/

    List payouts for the authenticated worker/provider.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='List payouts for current user.',
        responses={200: PayoutSerializer(many=True)}
    )
    def get(self, request: Request) -> Response:
        """List payouts."""
        user = request.user

        if user.role not in ('PROVIDER', 'INDIVIDUAL'):
            return Response(
                {'error': 'Only providers and individuals have payouts.'},
                status=status.HTTP_403_FORBIDDEN
            )

        payouts = Payout.objects.filter(recipient=user).order_by('-created_at')
        serializer = PayoutSerializer(payouts, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)
