"""
Views for the Bookings app.

Implements the complete booking lifecycle:
1. Customer creates booking -> PENDING_ACCEPTANCE
2. Worker accepts -> ACCEPTED_AWAITING_PAYMENT
3. Customer pays -> PAID
4. Worker starts moving -> ON_THE_MOVE
5. Worker arrives -> ARRIVED
6. Worker confirms completion -> COMPLETED_WORKER
7. Customer confirms completion -> COMPLETED_CUSTOMER
8. Both confirmed -> FINALIZED

Cancellation: Available at any point before FINALIZED with fee calculation.
"""

import logging

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import generics, permissions, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.users.models import UserRole

from .fees import get_cancellation_summary, get_remaining_cancellation_window_minutes
from .models import Booking, BookingStatus
from .serializers import (
    BookingAcceptSerializer,
    BookingCancelSerializer,
    BookingConfirmCustomerSerializer,
    BookingConfirmWorkerSerializer,
    BookingCreateSerializer,
    BookingDetailSerializer,
    BookingListSerializer,
    BookingSerializer,
    BookingStatusUpdateSerializer,
    PaymentConfirmSerializer,
    PaymentIntentRequestSerializer,
)
from .state_machine import BookingStateMachine

logger = logging.getLogger(__name__)


class BookingListCreateView(APIView):
    """
    GET /api/v1/bookings/
    POST /api/v1/bookings/

    List user's bookings or create a new booking.
    Creation enforces debt blocker (outstanding_balance must be 0).
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='List bookings for current user.',
        manual_parameters=[
            openapi.Parameter('status', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                             description='Filter by booking status'),
            openapi.Parameter('as_customer', openapi.IN_QUERY, type=openapi.TYPE_BOOLEAN,
                             description='Filter bookings where user is customer'),
            openapi.Parameter('as_worker', openapi.IN_QUERY, type=openapi.TYPE_BOOLEAN,
                             description='Filter bookings where user is worker'),
            openapi.Parameter('role_context', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                             enum=['customer', 'worker'],
                             description='Role context filter'),
        ],
        responses={200: BookingListSerializer(many=True)}
    )
    def get(self, request: Request) -> Response:
        """List bookings for the current user."""
        user = request.user

        # Admin sees all bookings
        if user.role == UserRole.ADMIN:
            queryset = Booking.objects.all()
        else:
            queryset = Booking.objects.filter(Q(customer=user) | Q(worker=user))

        # Filter by role perspective
        role_context = request.query_params.get('role_context')
        if role_context == 'customer':
            queryset = queryset.filter(customer=user)
        elif role_context == 'worker':
            queryset = queryset.filter(worker=user)
        else:
            # Legacy filter support
            as_customer = request.query_params.get('as_customer')
            if as_customer == 'true':
                queryset = queryset.filter(customer=user)

            as_worker = request.query_params.get('as_worker')
            if as_worker == 'true':
                queryset = queryset.filter(worker=user)

        # Filter by status
        status_filter = request.query_params.get('status')
        if status_filter:
            queryset = queryset.filter(status=status_filter.upper())

        queryset = queryset.select_related('customer', 'worker', 'service')
        queryset = queryset.order_by('-created_at')

        serializer = BookingListSerializer(queryset, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_description='Create a new booking (enforces debt blocker and pricing calculation).',
        request_body=BookingCreateSerializer,
        responses={
            201: BookingSerializer,
            400: 'Validation error',
            403: 'Outstanding balance - debt blocker',
        }
    )
    def post(self, request: Request) -> Response:
        """Create a new booking with debt blocker check and pricing calculation."""
        serializer = BookingCreateSerializer(
            data=request.data,
            context={'request': request}
        )
        serializer.is_valid(raise_exception=True)
        booking = serializer.save()

        return Response(
            BookingSerializer(booking).data,
            status=status.HTTP_201_CREATED
        )


class BookingDetailView(APIView):
    """
    GET /api/v1/bookings/<id>/

    Retrieve a booking's full details.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Get booking details with cancellation preview.',
        responses={200: BookingDetailSerializer, 404: 'Not found'}
    )
    def get(self, request: Request, pk: str) -> Response:
        """Get booking details."""
        try:
            booking = Booking.objects.select_related('customer', 'worker', 'service').get(id=pk)
        except Booking.DoesNotExist:
            return Response(
                {'error': 'Booking not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        user = request.user
        is_involved = (
            str(booking.customer.id) == str(user.id) or
            str(booking.worker.id) == str(user.id) or
            user.role == UserRole.ADMIN
        )

        if not is_involved:
            return Response(
                {'error': 'Access denied.'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = BookingDetailSerializer(booking, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class BookingAcceptView(APIView):
    """
    PUT /api/v1/bookings/<id>/accept/

    Worker accepts a pending booking.
    Transition: PENDING_ACCEPTANCE -> ACCEPTED_AWAITING_PAYMENT
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Accept a pending booking (Worker only).',
        request_body=BookingAcceptSerializer,
        responses={
            200: BookingSerializer,
            400: 'Invalid state',
            403: 'Not authorized',
        }
    )
    def put(self, request: Request, pk: str) -> Response:
        """Accept a booking."""
        try:
            booking = Booking.objects.select_related('customer', 'worker', 'service').get(id=pk)
        except Booking.DoesNotExist:
            return Response(
                {'error': 'Booking not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        try:
            BookingStateMachine.accept(booking, request.user)
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST if 'Cannot accept' in str(e) else status.HTTP_403_FORBIDDEN
            )

        return Response(
            BookingSerializer(booking).data,
            status=status.HTTP_200_OK
        )


class BookingStatusUpdateView(APIView):
    """
    PUT /api/v1/bookings/<id>/movement/

    Update worker movement status.
    Transitions: PAID -> ON_THE_MOVE, ON_THE_MOVE -> ARRIVED
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Update booking movement status (Worker only).',
        request_body=BookingStatusUpdateSerializer,
        responses={
            200: BookingSerializer,
            400: 'Invalid transition',
        }
    )
    def put(self, request: Request, pk: str) -> Response:
        """Update booking movement status."""
        try:
            booking = Booking.objects.select_related('customer', 'worker', 'service').get(id=pk)
        except Booking.DoesNotExist:
            return Response(
                {'error': 'Booking not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        serializer = BookingStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_status = serializer.validated_data['status']

        try:
            if new_status == BookingStatus.ON_THE_MOVE:
                BookingStateMachine.start_movement(booking, request.user)
            elif new_status == BookingStatus.ARRIVED:
                BookingStateMachine.mark_arrived(booking, request.user)
            else:
                return Response(
                    {'error': f'Invalid status update: {new_status}'},
                    status=status.HTTP_400_BAD_REQUEST
                )
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST if 'Cannot' in str(e) else status.HTTP_403_FORBIDDEN
            )

        return Response(
            BookingSerializer(booking).data,
            status=status.HTTP_200_OK
        )


class BookingConfirmWorkerView(APIView):
    """
    POST /api/v1/bookings/<id>/confirm-worker/

    Worker confirms job completion.
    Transition: ARRIVED -> COMPLETED_WORKER (or FINALIZED if customer already confirmed)
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Worker confirms completion.',
        request_body=BookingConfirmWorkerSerializer,
        responses={
            200: BookingSerializer,
            400: 'Invalid state',
            403: 'Not authorized',
        }
    )
    def post(self, request: Request, pk: str) -> Response:
        """Worker confirms completion."""
        try:
            booking = Booking.objects.select_related('customer', 'worker', 'service').get(id=pk)
        except Booking.DoesNotExist:
            return Response(
                {'error': 'Booking not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        serializer = BookingConfirmWorkerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        notes = serializer.validated_data.get('notes', '')

        try:
            BookingStateMachine.confirm_worker(booking, request.user, notes=notes)
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST if 'Cannot' in str(e) else status.HTTP_403_FORBIDDEN
            )

        return Response(
            {
                'booking': BookingSerializer(booking).data,
                'is_finalized': booking.is_finalized(),
            },
            status=status.HTTP_200_OK
        )


class BookingConfirmCustomerView(APIView):
    """
    POST /api/v1/bookings/<id>/confirm-customer/

    Customer confirms job completion with optional rating/review/tip.
    Transition: COMPLETED_WORKER -> FINALIZED
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Customer confirms completion and optionally rates/reviews/tips.',
        request_body=BookingConfirmCustomerSerializer,
        responses={
            200: BookingSerializer,
            400: 'Invalid state',
            403: 'Not authorized',
        }
    )
    def post(self, request: Request, pk: str) -> Response:
        """Customer confirms completion."""
        try:
            booking = Booking.objects.select_related('customer', 'worker', 'service').get(id=pk)
        except Booking.DoesNotExist:
            return Response(
                {'error': 'Booking not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        serializer = BookingConfirmCustomerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        rating = serializer.validated_data.get('rating')
        review = serializer.validated_data.get('review', '')
        tip = serializer.validated_data.get('tip', Decimal('0.00'))

        try:
            BookingStateMachine.confirm_customer(
                booking, request.user, rating=rating, review=review, tip=tip
            )
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST if 'Cannot' in str(e) else status.HTTP_403_FORBIDDEN
            )

        return Response(
            {
                'booking': BookingSerializer(booking).data,
                'is_finalized': booking.is_finalized(),
            },
            status=status.HTTP_200_OK
        )


class BookingCancelView(APIView):
    """
    POST /api/v1/bookings/<id>/cancel/

    Cancel a booking with automatic fee calculation.
    Fee applies if < 60 mins before scheduled time and status >= ON_THE_MOVE.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Cancel a booking with fee calculation.',
        request_body=BookingCancelSerializer,
        responses={
            200: 'Cancellation result with fee details',
            400: 'Cannot cancel in current state',
            403: 'Not authorized',
        }
    )
    def post(self, request: Request, pk: str) -> Response:
        """Cancel a booking."""
        try:
            booking = Booking.objects.select_related('customer', 'worker', 'service').get(id=pk)
        except Booking.DoesNotExist:
            return Response(
                {'error': 'Booking not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        serializer = BookingCancelSerializer(
            data=request.data,
            context={'booking': booking}
        )
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data.get('reason', '')

        # Preview mode - return what would happen without actually cancelling
        preview = request.query_params.get('preview', 'false').lower() == 'true'
        if preview:
            summary = get_cancellation_summary(booking, request.user)
            return Response({
                'preview': True,
                'fee_applied': summary['is_fee_applicable'],
                'fee_amount': str(summary['fee_amount']),
                'refund_amount': str(summary['refund_amount']),
                'adds_to_balance': str(summary['adds_to_balance']),
                'time_window_minutes': summary['time_window_minutes'],
                'fee_percentage': summary['fee_percentage'],
            }, status=status.HTTP_200_OK)

        try:
            BookingStateMachine.cancel(booking, request.user, reason=reason)
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST if 'Cannot cancel' in str(e) else status.HTTP_403_FORBIDDEN
            )

        fee_applied = booking.cancellation_fee > 0
        refund_amount = booking.total_amount - booking.cancellation_fee if fee_applied else booking.total_amount

        return Response({
            'success': True,
            'booking': BookingSerializer(booking).data,
            'fee_applied': fee_applied,
            'fee_amount': str(booking.cancellation_fee),
            'refund_amount': str(refund_amount),
            'status': booking.status,
        }, status=status.HTTP_200_OK)


class BookingPaymentIntentView(APIView):
    """
    POST /api/v1/bookings/<id>/payment-intent/

    Create a Stripe PaymentIntent for escrow payment.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Create a Stripe PaymentIntent for escrow (Customer only).',
        request_body=PaymentIntentRequestSerializer,
        responses={
            201: 'PaymentIntent created',
            400: 'Validation error',
            403: 'Not authorized',
        }
    )
    def post(self, request: Request, pk: str) -> Response:
        """Create PaymentIntent for booking."""
        try:
            booking = Booking.objects.select_related('customer', 'worker', 'service').get(id=pk)
        except Booking.DoesNotExist:
            return Response(
                {'error': 'Booking not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Only customer can pay
        if str(booking.customer.id) != str(request.user.id):
            return Response(
                {'error': 'Only the customer can pay for this booking.'},
                status=status.HTTP_403_FORBIDDEN
            )

        if booking.status != BookingStatus.ACCEPTED_AWAITING_PAYMENT:
            return Response(
                {'error': f'Booking is not awaiting payment (current: {booking.status}).'},
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = PaymentIntentRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            from apps.payments.stripe_client import StripeEscrow
            result = StripeEscrow.create_payment_intent(
                booking,
                payment_method_id=serializer.validated_data.get('payment_method_id')
            )
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

        return Response(result, status=status.HTTP_201_CREATED)


class BookingPaymentConfirmView(APIView):
    """
    POST /api/v1/bookings/<id>/confirm-payment/

    Confirm payment and transition booking to PAID.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Confirm payment and mark booking as PAID.',
        request_body=PaymentConfirmSerializer,
        responses={
            200: 'Payment confirmed, booking PAID',
            400: 'Validation error',
        }
    )
    def post(self, request: Request, pk: str) -> Response:
        """Confirm payment for booking."""
        try:
            booking = Booking.objects.select_related('customer', 'worker', 'service').get(id=pk)
        except Booking.DoesNotExist:
            return Response(
                {'error': 'Booking not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        serializer = PaymentConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment_intent_id = serializer.validated_data['payment_intent_id']

        try:
            BookingStateMachine.mark_paid(booking, payment_intent_id)
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

        return Response({
            'success': True,
            'booking_status': booking.status,
            'payment_intent_id': payment_intent_id,
        }, status=status.HTTP_200_OK)


class BookingCancellationPreviewView(APIView):
    """
    GET /api/v1/bookings/<id>/cancel-preview/

    Preview cancellation fees before actually cancelling.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Preview cancellation fee calculation.',
        responses={
            200: 'Cancellation preview',
            403: 'Not authorized',
        }
    )
    def get(self, request: Request, pk: str) -> Response:
        """Preview cancellation details."""
        try:
            booking = Booking.objects.select_related('customer', 'worker', 'service').get(id=pk)
        except Booking.DoesNotExist:
            return Response(
                {'error': 'Booking not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        user = request.user
        is_customer = str(booking.customer.id) == str(user.id)
        is_worker = str(booking.worker.id) == str(user.id)

        if not (is_customer or is_worker):
            return Response(
                {'error': 'Only customer or worker can preview cancellation.'},
                status=status.HTTP_403_FORBIDDEN
            )

        summary = get_cancellation_summary(booking, user)
        remaining_minutes = get_remaining_cancellation_window_minutes(booking)

        return Response({
            'can_cancel': booking.can_cancel,
            'current_status': booking.status,
            'fee_applied': summary['is_fee_applicable'],
            'fee_amount': str(summary['fee_amount']),
            'refund_amount': str(summary['refund_amount']),
            'adds_to_balance': str(summary['adds_to_balance']),
            'is_worker_cancel': summary['is_worker_cancel'],
            'remaining_cancellation_minutes': remaining_minutes,
            'fee_percentage': summary['fee_percentage'],
            'time_window_minutes': summary['time_window_minutes'],
        }, status=status.HTTP_200_OK)


class BookingCompletionStatusView(APIView):
    """
    GET /api/v1/bookings/<id>/completion-status/

    Returns who has confirmed completion and who hasn't.
    Used by both mobile and web clients to show the dual confirmation UI.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Get completion confirmation status for both parties.',
        responses={
            200: 'Completion status details',
            403: 'Not authorized',
            404: 'Booking not found',
        }
    )
    def get(self, request: Request, pk: str) -> Response:
        """Get who has confirmed completion and who hasn't."""
        try:
            booking = Booking.objects.select_related('customer', 'worker', 'service').get(id=pk)
        except Booking.DoesNotExist:
            return Response(
                {'error': 'Booking not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        user = request.user
        is_customer = str(booking.customer.id) == str(user.id)
        is_worker = str(booking.worker.id) == str(user.id)
        is_admin = user.role == UserRole.ADMIN

        if not (is_customer or is_worker or is_admin):
            return Response(
                {'error': 'Only involved parties can view completion status.'},
                status=status.HTTP_403_FORBIDDEN
            )

        return Response({
            'bookingId': str(booking.id),
            'status': booking.status,
            'workerConfirmed': {
                'confirmed': booking.worker_confirmed_at is not None,
                'confirmedAt': booking.worker_confirmed_at.isoformat() if booking.worker_confirmed_at else None,
                'notes': booking.worker_confirmation_notes or None,
            },
            'customerConfirmed': {
                'confirmed': booking.customer_confirmed_at is not None,
                'confirmedAt': booking.customer_confirmed_at.isoformat() if booking.customer_confirmed_at else None,
                'rating': booking.customer_rating,
                'review': booking.customer_review or None,
                'tip': str(booking.customer_tip) if booking.customer_tip > 0 else None,
            },
            'isFinalized': booking.status == BookingStatus.FINALIZED,
            'finalizedAt': booking.finalized_at.isoformat() if booking.finalized_at else None,
            # For convenience: what actions can the current user take?
            'actions': {
                'canConfirmAsWorker': is_worker and booking.status == BookingStatus.ARRIVED,
                'canConfirmAsCustomer': is_customer and booking.status == BookingStatus.COMPLETED_WORKER,
                'canDispute': (is_customer or is_worker) and booking.status in [
                    BookingStatus.COMPLETED_WORKER, BookingStatus.COMPLETED_CUSTOMER
                ],
            }
        }, status=status.HTTP_200_OK)
