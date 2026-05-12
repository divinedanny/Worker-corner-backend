"""
Serializers for the Bookings app.

Handles booking creation with debt blocking, pricing calculation,
status transitions, dual confirmation, and cancellation with fee calculation.
"""

from decimal import Decimal

from django.contrib.gis.geos import Point
from rest_framework import serializers

from apps.services.models import PriceType, Service
from apps.users.models import Classification, Notification, NotificationType, User, UserRole, VettingStatus

from .fees import get_cancellation_summary
from .models import Booking, BookingStatus


class BookingSerializer(serializers.ModelSerializer):
    """Full serializer for reading booking data."""

    customer_name = serializers.CharField(source='customer.full_name', read_only=True)
    worker_name = serializers.CharField(source='worker.full_name', read_only=True)
    service_title = serializers.CharField(source='service.title', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    can_cancel = serializers.BooleanField(read_only=True)
    can_have_extra_charges = serializers.BooleanField(read_only=True)
    is_fully_confirmed = serializers.BooleanField(read_only=True)

    class Meta:
        model = Booking
        fields = [
            'id', 'customer', 'customer_name', 'worker', 'worker_name',
            'service', 'service_title', 'status', 'status_display',
            'duration', 'duration_type', 'location_coords', 'location_address',
            'subtotal', 'platform_fee', 'total_amount', 'payout_amount',
            'stripe_payment_intent_id', 'customer_tip',
            'total_amount', 'cancellation_fee', 'cancellation_reason',
            'cancelled_by', 'customer_confirmation_notes', 'worker_confirmation_notes',
            'customer_confirmed_at', 'worker_confirmed_at',
            'customer_rating', 'customer_review',
            'can_cancel', 'can_have_extra_charges', 'is_fully_confirmed',
            'has_extra_charges',
            'scheduled_time', 'started_at', 'arrived_at', 'completed_at',
            'cancelled_at', 'finalized_at', 'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'status', 'subtotal', 'platform_fee', 'total_amount', 'payout_amount',
            'cancellation_fee', 'cancellation_reason',
            'cancelled_by', 'customer_confirmed_at', 'worker_confirmed_at',
            'started_at', 'arrived_at', 'completed_at', 'cancelled_at',
            'finalized_at', 'created_at', 'updated_at',
        ]


class BookingDetailSerializer(serializers.ModelSerializer):
    """Detailed serializer with full related data."""

    customer_name = serializers.CharField(source='customer.full_name', read_only=True)
    customer_email = serializers.CharField(source='customer.email', read_only=True)
    worker_name = serializers.CharField(source='worker.full_name', read_only=True)
    worker_email = serializers.CharField(source='worker.email', read_only=True)
    worker_classification = serializers.CharField(source='worker.classification', read_only=True)
    service_title = serializers.CharField(source='service.title', read_only=True)
    service_description = serializers.CharField(source='service.description', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    can_cancel = serializers.BooleanField(read_only=True)
    can_have_extra_charges = serializers.BooleanField(read_only=True)
    is_fully_confirmed = serializers.BooleanField(read_only=True)
    cancellation_window_remaining_min = serializers.SerializerMethodField()
    cancellation_summary = serializers.SerializerMethodField()

    class Meta:
        model = Booking
        fields = [
            'id', 'customer', 'customer_name', 'customer_email',
            'worker', 'worker_name', 'worker_email', 'worker_classification',
            'service', 'service_title', 'service_description',
            'status', 'status_display',
            'duration', 'duration_type', 'location_coords', 'location_address',
            'subtotal', 'platform_fee', 'total_amount', 'payout_amount',
            'stripe_payment_intent_id', 'customer_tip',
            'cancellation_fee', 'cancellation_reason', 'cancelled_by',
            'customer_confirmation_notes', 'worker_confirmation_notes',
            'customer_confirmed_at', 'worker_confirmed_at',
            'customer_rating', 'customer_review',
            'can_cancel', 'can_have_extra_charges', 'is_fully_confirmed',
            'has_extra_charges', 'cancellation_window_remaining_min',
            'cancellation_summary',
            'scheduled_time', 'started_at', 'arrived_at', 'completed_at',
            'cancelled_at', 'finalized_at', 'created_at', 'updated_at',
        ]
        read_only_fields = fields

    def get_cancellation_window_remaining_min(self, obj):
        """Get remaining minutes in cancellation window."""
        from .fees import get_remaining_cancellation_window_minutes
        return get_remaining_cancellation_window_minutes(obj)

    def get_cancellation_summary(self, obj):
        """Get cancellation summary if user is customer."""
        request = self.context.get('request')
        if request and request.user and request.user == obj.customer:
            summary = get_cancellation_summary(obj, request.user)
            return {
                'fee_amount': str(summary['fee_amount']),
                'refund_amount': str(summary['refund_amount']),
                'is_fee_applicable': summary['is_fee_applicable'],
                'fee_percentage': summary['fee_percentage'],
                'time_window_minutes': summary['time_window_minutes'],
            }
        return None


class BookingListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for booking lists."""

    customer_name = serializers.CharField(source='customer.full_name', read_only=True)
    worker_name = serializers.CharField(source='worker.full_name', read_only=True)
    service_title = serializers.CharField(source='service.title', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = Booking
        fields = [
            'id', 'customer_name', 'worker_name', 'service_title',
            'status', 'status_display', 'total_amount', 'subtotal',
            'scheduled_time', 'location_address', 'created_at',
        ]


class BookingCreateSerializer(serializers.Serializer):
    """
    Serializer for creating a booking.

    Enforces:
    - Debt blocker: customer must have outstanding_balance == 0
    - Worker vetting: worker must be APPROVED
    - Service availability: service must be active
    - Pricing calculation: subtotal, platform_fee, total, payout
    """

    service_id = serializers.UUIDField(write_only=True)
    duration = serializers.IntegerField(min_value=1, write_only=True)
    lat = serializers.FloatField(write_only=True, min_value=-90, max_value=90)
    lng = serializers.FloatField(write_only=True, min_value=-180, max_value=180)
    location_address = serializers.CharField(required=False, allow_blank=True, write_only=True)
    scheduled_time = serializers.DateTimeField(write_only=True)
    notes = serializers.CharField(required=False, allow_blank=True, write_only=True)

    # Output fields
    id = serializers.UUIDField(read_only=True)
    status = serializers.CharField(read_only=True)
    subtotal = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    platform_fee = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    total_amount = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    payout_amount = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    customer = serializers.UUIDField(source='customer.id', read_only=True)
    worker = serializers.UUIDField(source='worker.id', read_only=True)
    service = serializers.UUIDField(source='service.id', read_only=True)
    duration_type = serializers.CharField(read_only=True)

    def validate(self, data: dict) -> dict:
        """Validate booking creation constraints."""
        request = self.context.get('request')
        if not request:
            raise serializers.ValidationError('Request context required.')

        customer = request.user

        # Debt Blocker: Check outstanding balance
        if customer.outstanding_balance > 0:
            raise serializers.ValidationError(
                {
                    'detail': (
                        f'You have an outstanding balance of ${customer.outstanding_balance}. '
                        'Please settle your debt before creating a new booking.'
                    ),
                    'code': 'OUTSTANDING_OBLIGATION',
                    'debt_amount': str(customer.outstanding_balance),
                    'settlement_url': '/api/v1/payments/settle-debt',
                }
            )

        # Validate service
        service_id = data.get('service_id')
        try:
            service = Service.objects.select_related('owner').get(
                id=service_id, is_active=True
            )
        except Service.DoesNotExist:
            raise serializers.ValidationError(
                {'service_id': 'Service not found or is inactive.'}
            )

        worker = service.owner

        # Verify service owner is approved
        if worker.vetting_status != VettingStatus.APPROVED:
            raise serializers.ValidationError(
                {'service_id': 'Service provider is not approved yet.'}
            )

        if worker.role not in (UserRole.PROVIDER, UserRole.INDIVIDUAL):
            raise serializers.ValidationError(
                {'service_id': 'Selected service provider cannot offer services.'}
            )

        # Validate scheduled_time is in the future
        from django.utils import timezone
        scheduled_time = data.get('scheduled_time')
        if scheduled_time and scheduled_time <= timezone.now():
            raise serializers.ValidationError(
                {'scheduled_time': 'Scheduled time must be in the future.'}
            )

        # Calculate pricing
        duration = data.get('duration', 1)
        pricing = self._calculate_pricing(service.rate, duration)

        # Store validated objects for create()
        data['_service'] = service
        data['_worker'] = worker
        data['_customer'] = customer
        data['_pricing'] = pricing
        data['duration_type'] = service.price_type

        return data

    def _calculate_pricing(self, rate: Decimal, duration: int) -> dict:
        """Calculate booking pricing with platform fee."""
        subtotal = Decimal(duration) * Decimal(rate)
        platform_fee = (subtotal * Decimal('0.10')).quantize(Decimal('0.01'))
        total_amount = (subtotal + platform_fee).quantize(Decimal('0.01'))
        payout_amount = (subtotal * Decimal('0.90')).quantize(Decimal('0.01'))

        return {
            'subtotal': subtotal,
            'platform_fee': platform_fee,
            'total_amount': total_amount,
            'payout_amount': payout_amount,
        }

    def create(self, validated_data: dict) -> Booking:
        """Create booking with calculated pricing."""
        service = validated_data.pop('_service')
        worker = validated_data.pop('_worker')
        customer = validated_data.pop('_customer')
        pricing = validated_data.pop('_pricing')

        # Pop write-only fields
        validated_data.pop('service_id', None)
        validated_data.pop('lat', None)
        validated_data.pop('lng', None)
        validated_data.pop('notes', None)

        # Create location Point
        lat = validated_data.pop('lat', 0)
        lng = validated_data.pop('lng', 0)
        point = Point(lng, lat, srid=4326)

        # Create booking
        booking = Booking.objects.create(
            customer=customer,
            worker=worker,
            service=service,
            duration=validated_data.get('duration', 1),
            duration_type=service.price_type,
            location_coords=point,
            location_address=validated_data.get('location_address', ''),
            scheduled_time=validated_data.get('scheduled_time'),
            subtotal=pricing['subtotal'],
            platform_fee=pricing['platform_fee'],
            total_amount=pricing['total_amount'],
            payout_amount=pricing['payout_amount'],
        )

        return booking


class BookingAcceptSerializer(serializers.Serializer):
    """Serializer for worker accepting a booking."""
    pass  # No additional data needed


class BookingStatusUpdateSerializer(serializers.Serializer):
    """Serializer for updating booking status (worker movement)."""

    status = serializers.ChoiceField(
        choices=[
            (BookingStatus.ON_THE_MOVE, 'On The Move'),
            (BookingStatus.ARRIVED, 'Arrived'),
        ]
    )


class BookingConfirmWorkerSerializer(serializers.Serializer):
    """Serializer for worker confirming completion."""

    notes = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class BookingConfirmCustomerSerializer(serializers.Serializer):
    """Serializer for customer confirming completion with optional rating/review/tip."""

    rating = serializers.IntegerField(min_value=1, max_value=5, required=False)
    review = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    tip = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal('0.00'),
        required=False, default=Decimal('0.00')
    )


class BookingCancelSerializer(serializers.Serializer):
    """Serializer for cancelling a booking."""

    reason = serializers.CharField(required=False, allow_blank=True, max_length=1000)

    def validate(self, data: dict) -> dict:
        """Validate cancellation is allowed."""
        booking = self.context.get('booking')
        if not booking:
            raise serializers.ValidationError('Booking context required.')

        if not booking.can_cancel:
            raise serializers.ValidationError(
                f'This booking cannot be cancelled in its current state ({booking.status}).'
            )

        return data


class PaymentIntentRequestSerializer(serializers.Serializer):
    """Serializer for creating a Stripe PaymentIntent."""

    booking_id = serializers.UUIDField(required=True)
    payment_method_id = serializers.CharField(
        required=True, help_text='Stripe PaymentMethod ID'
    )


class PaymentConfirmSerializer(serializers.Serializer):
    """Serializer for confirming payment and transitioning booking to PAID."""

    booking_id = serializers.UUIDField(required=True)
    payment_intent_id = serializers.CharField(required=True)
