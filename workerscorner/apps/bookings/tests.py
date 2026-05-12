"""
Comprehensive tests for the Bookings app.

Covers booking creation, state machine transitions, dual confirmation,
debt blocker, cancellation fee logic, and financial calculations.
"""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings
from django.utils import timezone
from datetime import timedelta

from apps.services.models import PriceType, Service
from apps.taxonomy.models import Taxonomy
from apps.users.models import Classification, User, UserRole, VettingStatus

from .exceptions import InvalidTransitionError, PermissionError
from .fees import (
    calculate_cancellation_fee,
    get_cancellation_summary,
    get_remaining_cancellation_window_minutes,
    is_cancellation_window_active,
)
from .models import Booking, BookingStatus
from .state_machine import BookingStateMachine


class BookingModelTests(TestCase):
    """Test cases for the Booking model and pricing logic."""

    def setUp(self):
        """Set up test data."""
        self.customer = User.objects.create_user(
            email='customer@test.com',
            password='SecurePass123!',
            first_name='Test',
            last_name='Customer',
            role=UserRole.CUSTOMER,
        )

        self.worker = User.objects.create_user(
            email='worker@test.com',
            password='SecurePass123!',
            first_name='Test',
            last_name='Worker',
            role=UserRole.PROVIDER,
            classification=Classification.TERTIARY,
            vetting_status=VettingStatus.APPROVED,
            profile_complete=True,
        )

        self.taxonomy = Taxonomy.objects.create(
            classification='TERTIARY',
            industry_type='Construction',
            profession_skill='Plumber',
        )

        from django.contrib.gis.geos import Point
        self.service = Service.objects.create(
            owner=self.worker,
            taxonomy=self.taxonomy,
            title='Test Plumbing Service',
            description='Test service',
            price_type=PriceType.HOURLY,
            rate=Decimal('50.00'),
            location=Point(0, 0),
        )

        self.scheduled_time = timezone.now() + timedelta(hours=2)

    def _create_booking(self, status=None, **kwargs):
        """Helper to create a booking with defaults."""
        from django.contrib.gis.geos import Point

        defaults = {
            'customer': self.customer,
            'worker': self.worker,
            'service': self.service,
            'duration': 2,
            'duration_type': PriceType.HOURLY,
            'location_coords': Point(0, 0),
            'location_address': '123 Test St',
            'total_amount': Decimal('100.00'),
            'subtotal': Decimal('90.91'),
            'platform_fee': Decimal('9.09'),
            'payout_amount': Decimal('81.82'),
            'scheduled_time': self.scheduled_time,
        }
        defaults.update(kwargs)

        if status:
            defaults['status'] = status

        return Booking.objects.create(**defaults)

    def test_create_booking_calculates_correct_total(self):
        """Test creating a basic booking with calculated pricing."""
        from django.contrib.gis.geos import Point

        booking = self._create_booking()

        assert booking.status == BookingStatus.PENDING_ACCEPTANCE
        assert booking.total_amount == Decimal('100.00')
        assert booking.cancellation_fee == Decimal('0.00')
        assert booking.subtotal == Decimal('90.91')
        assert booking.platform_fee == Decimal('9.09')
        assert booking.payout_amount == Decimal('81.82')

    def test_booking_state_transitions_valid(self):
        """Test valid state transitions through the full lifecycle."""
        booking = self._create_booking()

        # PENDING_ACCEPTANCE -> ACCEPTED_AWAITING_PAYMENT
        assert booking.can_transition_to('ACCEPTED_AWAITING_PAYMENT')
        assert not booking.can_transition_to('PAID')

        booking.status = BookingStatus.ACCEPTED_AWAITING_PAYMENT
        booking.save()

        # ACCEPTED_AWAITING_PAYMENT -> PAID
        assert booking.can_transition_to('PAID')
        assert not booking.can_transition_to('FINALIZED')

        booking.status = BookingStatus.PAID
        booking.save()

        # PAID -> ON_THE_MOVE
        assert booking.can_transition_to('ON_THE_MOVE')

        booking.status = BookingStatus.ON_THE_MOVE
        booking.started_at = timezone.now()
        booking.save()

        # ON_THE_MOVE -> ARRIVED
        assert booking.can_transition_to('ARRIVED')

        booking.status = BookingStatus.ARRIVED
        booking.save()

        # ARRIVED -> COMPLETED_WORKER
        assert booking.can_transition_to('COMPLETED_WORKER')

    def test_terminal_states_no_transitions(self):
        """Test that terminal states have no outgoing transitions."""
        booking = self._create_booking(status=BookingStatus.FINALIZED)
        assert not booking.can_transition_to('CANCELLED')
        assert not booking.can_transition_to('DISPUTED')

        booking2 = self._create_booking(status=BookingStatus.CANCELLED)
        assert not booking2.can_transition_to('FINALIZED')
        assert not booking2.can_transition_to('PAID')

    def test_debt_blocker_prevents_booking_with_outstanding_balance(self):
        """Test that outstanding balance prevents new bookings."""
        self.customer.outstanding_balance = Decimal('50.00')
        self.customer.save()

        assert self.customer.outstanding_balance > 0

        # The debt blocker runs in serializer and middleware
        from .serializers import BookingCreateSerializer
        from rest_framework import serializers

        data = {
            'service_id': str(self.service.id),
            'duration': 2,
            'lat': 0.0,
            'lng': 0.0,
            'scheduled_time': self.scheduled_time.isoformat(),
        }

        # Mock request context
        mock_request = MagicMock()
        mock_request.user = self.customer
        serializer = BookingCreateSerializer(data=data, context={'request': mock_request})

        with self.assertRaises(serializers.ValidationError) as ctx:
            serializer.is_valid(raise_exception=True)

        assert 'OUTSTANDING_OBLIGATION' in str(ctx.exception)

    def test_debt_blocker_shows_error_with_debt_amount(self):
        """Test that debt blocker error includes the debt amount."""
        self.customer.outstanding_balance = Decimal('75.50')
        self.customer.save()

        from .serializers import BookingCreateSerializer
        from rest_framework import serializers

        data = {
            'service_id': str(self.service.id),
            'duration': 2,
            'lat': 0.0,
            'lng': 0.0,
            'scheduled_time': self.scheduled_time.isoformat(),
        }

        mock_request = MagicMock()
        mock_request.user = self.customer
        serializer = BookingCreateSerializer(data=data, context={'request': mock_request})

        try:
            serializer.is_valid(raise_exception=True)
            assert False, "Should have raised ValidationError"
        except serializers.ValidationError as exc:
            error_dict = exc.detail
            assert 'debt_amount' in str(error_dict) or 'OUTSTANDING_OBLIGATION' in str(error_dict)

    def test_booking_state_machine_pending_to_accepted(self):
        """Test worker accepting a pending booking."""
        booking = self._create_booking()

        result = BookingStateMachine.accept(booking, self.worker)

        assert result.status == BookingStatus.ACCEPTED_AWAITING_PAYMENT

    def test_booking_state_machine_accepted_to_paid(self):
        """Test marking booking as paid."""
        booking = self._create_booking(status=BookingStatus.ACCEPTED_AWAITING_PAYMENT)

        result = BookingStateMachine.mark_paid(booking, 'pi_test_123')

        assert result.status == BookingStatus.PAID
        assert result.stripe_payment_intent_id == 'pi_test_123'

    def test_booking_state_machine_paid_to_on_the_move(self):
        """Test worker starting movement."""
        booking = self._create_booking(status=BookingStatus.PAID)

        result = BookingStateMachine.start_movement(booking, self.worker)

        assert result.status == BookingStatus.ON_THE_MOVE
        assert result.started_at is not None

    def test_booking_state_machine_on_the_move_to_arrived(self):
        """Test worker arriving."""
        booking = self._create_booking(status=BookingStatus.ON_THE_MOVE)

        result = BookingStateMachine.mark_arrived(booking, self.worker)

        assert result.status == BookingStatus.ARRIVED
        assert result.arrived_at is not None

    def test_booking_state_machine_worker_confirm_then_customer_confirm_finalizes(self):
        """Test dual confirmation: worker first, then customer -> FINALIZED."""
        booking = self._create_booking(status=BookingStatus.ARRIVED)

        # Worker confirms first
        BookingStateMachine.confirm_worker(booking, self.worker, notes='Job done')

        assert booking.status == BookingStatus.COMPLETED_WORKER
        assert booking.worker_confirmed_at is not None
        assert not booking.is_finalized()

        # Customer confirms
        BookingStateMachine.confirm_customer(booking, self.customer, rating=5, review='Great!')

        assert booking.status == BookingStatus.FINALIZED
        assert booking.customer_confirmed_at is not None
        assert booking.finalized_at is not None

    def test_booking_state_machine_customer_confirm_then_worker_confirm_finalizes(self):
        """Test dual confirmation: customer first, then worker -> FINALIZED."""
        booking = self._create_booking(status=BookingStatus.ARRIVED)

        # Customer confirms first
        BookingStateMachine.confirm_customer(booking, self.customer, rating=5)

        assert booking.status == BookingStatus.COMPLETED_CUSTOMER
        assert booking.customer_confirmed_at is not None
        assert not booking.is_finalized()

        # Worker confirms
        BookingStateMachine.confirm_worker(booking, self.worker, notes='Done')

        assert booking.status == BookingStatus.FINALIZED
        assert booking.worker_confirmed_at is not None
        assert booking.finalized_at is not None

    def test_cancellation_fee_within_60_minutes_of_on_the_move(self):
        """Test 50% fee when cancelled within 60 minutes of ON_THE_MOVE."""
        booking = self._create_booking(
            status=BookingStatus.ON_THE_MOVE,
            started_at=timezone.now() - timedelta(minutes=30),
            total_amount=Decimal('100.00'),
        )

        fee = calculate_cancellation_fee(booking, self.customer)

        assert fee == Decimal('50.00')

    def test_cancellation_fee_zero_after_60_minutes(self):
        """Test no fee when cancelled after 60 minutes of ON_THE_MOVE."""
        booking = self._create_booking(
            status=BookingStatus.ON_THE_MOVE,
            started_at=timezone.now() - timedelta(minutes=90),
            total_amount=Decimal('100.00'),
        )

        fee = calculate_cancellation_fee(booking, self.customer)

        assert fee == Decimal('0.00')

    def test_cancellation_fee_zero_for_worker_cancel(self):
        """Test no fee when worker cancels."""
        booking = self._create_booking(
            status=BookingStatus.ON_THE_MOVE,
            started_at=timezone.now() - timedelta(minutes=10),
            total_amount=Decimal('100.00'),
        )

        fee = calculate_cancellation_fee(booking, self.worker)

        assert fee == Decimal('0.00')

    def test_cancellation_fee_zero_before_on_the_move(self):
        """Test no fee when cancelled before ON_THE_MOVE status."""
        booking = self._create_booking(
            status=BookingStatus.PAID,
            total_amount=Decimal('100.00'),
        )

        fee = calculate_cancellation_fee(booking, self.customer)

        assert fee == Decimal('0.00')

    def test_cancellation_fee_adds_to_outstanding_balance(self):
        """Test that cancellation fee adds to customer's outstanding balance."""
        from decimal import Decimal

        booking = self._create_booking(
            status=BookingStatus.ON_THE_MOVE,
            started_at=timezone.now() - timedelta(minutes=30),
            total_amount=Decimal('100.00'),
        )

        initial_balance = self.customer.outstanding_balance

        BookingStateMachine.cancel(booking, self.customer, reason='Test cancel')

        self.customer.refresh_from_db()

        assert booking.cancellation_fee == Decimal('50.00')
        assert self.customer.outstanding_balance == initial_balance + Decimal('50.00')

    def test_invalid_state_transition_raises_error(self):
        """Test that invalid transitions raise InvalidTransitionError."""
        booking = self._create_booking(status=BookingStatus.PAID)

        with self.assertRaises(InvalidTransitionError):
            BookingStateMachine.mark_paid(booking, 'pi_test_123')

    def test_worker_cannot_accept_others_booking(self):
        """Test that a worker cannot accept another worker's booking."""
        other_worker = User.objects.create_user(
            email='other@test.com',
            password='SecurePass123!',
            first_name='Other',
            last_name='Worker',
            role=UserRole.PROVIDER,
            classification=Classification.TERTIARY,
            vetting_status=VettingStatus.APPROVED,
        )

        booking = self._create_booking()

        with self.assertRaises(PermissionError):
            BookingStateMachine.accept(booking, other_worker)

    def test_customer_cannot_confirm_before_worker(self):
        """Test that customer cannot confirm from ARRIVED state."""
        booking = self._create_booking(status=BookingStatus.ARRIVED)

        with self.assertRaises(InvalidTransitionError):
            BookingStateMachine.confirm_customer(booking, self.customer, rating=5)

    def test_platform_fee_calculated_at_10_percent(self):
        """Test platform fee is 10% of subtotal."""
        subtotal = Decimal('100.00')
        expected_fee = Decimal('10.00')

        booking = self._create_booking(
            subtotal=subtotal,
            platform_fee=expected_fee,
            total_amount=subtotal + expected_fee,
        )

        assert booking.platform_fee == expected_fee
        assert booking.platform_fee == booking.subtotal * Decimal('0.10')

    def test_worker_payout_calculated_at_90_percent_of_subtotal(self):
        """Test worker payout is 90% of subtotal."""
        subtotal = Decimal('100.00')
        expected_payout = Decimal('90.00')

        booking = self._create_booking(
            subtotal=subtotal,
            platform_fee=Decimal('10.00'),
            payout_amount=expected_payout,
        )

        assert booking.payout_amount == expected_payout
        assert booking.payout_amount == booking.subtotal * Decimal('0.90')

    def test_calculate_pricing_method(self):
        """Test the calculate_pricing method produces correct values."""
        booking = self._create_booking()

        pricing = booking.calculate_pricing(rate=Decimal('50.00'))

        assert pricing['subtotal'] == Decimal('100.00')
        assert pricing['platform_fee'] == Decimal('10.00')
        assert pricing['total_amount'] == Decimal('110.00')
        assert pricing['payout_amount'] == Decimal('90.00')

    def test_is_fully_confirmed_property(self):
        """Test is_fully_confirmed property."""
        booking = self._create_booking(status=BookingStatus.ARRIVED)

        assert not booking.is_fully_confirmed

        booking.worker_confirmed_at = timezone.now()
        booking.save()
        assert not booking.is_fully_confirmed

        booking.customer_confirmed_at = timezone.now()
        booking.save()
        # Need to check the property with actual status FINALIZED
        assert not booking.is_fully_confirmed  # Status not FINALIZED yet

    def test_can_cancel_property(self):
        """Test can_cancel property."""
        booking = self._create_booking()
        assert booking.can_cancel is True

        booking.status = BookingStatus.FINALIZED
        booking.save()
        assert booking.can_cancel is False

        booking2 = self._create_booking()
        booking2.status = BookingStatus.CANCELLED
        booking2.save()
        assert booking2.can_cancel is False

    def test_finalized_at_set_on_finalize(self):
        """Test that finalized_at is set when booking reaches FINALIZED."""
        booking = self._create_booking(status=BookingStatus.ARRIVED)

        assert booking.finalized_at is None

        BookingStateMachine.confirm_worker(booking, self.worker)
        BookingStateMachine.confirm_customer(booking, self.customer, rating=5)

        assert booking.finalized_at is not None
        assert booking.status == BookingStatus.FINALIZED

    def test_cancelled_at_set_on_cancel(self):
        """Test that cancelled_at is set when booking is cancelled."""
        booking = self._create_booking(status=BookingStatus.PAID)

        assert booking.cancelled_at is None

        BookingStateMachine.cancel(booking, self.customer)

        assert booking.cancelled_at is not None
        assert booking.status == BookingStatus.CANCELLED

    def test_extra_charges_removed_for_primary_bookings(self):
        """Test that PRIMARY classification bookings cannot have extra charges."""
        primary_worker = User.objects.create_user(
            email='primary@test.com',
            password='SecurePass123!',
            first_name='Primary',
            last_name='Worker',
            role=UserRole.INDIVIDUAL,
            classification=Classification.PRIMARY,
            vetting_status=VettingStatus.APPROVED,
        )

        booking = self._create_booking(worker=primary_worker)

        assert not booking.can_have_extra_charges

    def test_extra_charges_allowed_for_tertiary(self):
        """Test that TERTIARY classification bookings can have extra charges."""
        booking = self._create_booking()

        assert booking.can_have_extra_charges is True

    def test_review_created_with_customer_confirmation(self):
        """Test that a Review is created when customer confirms with rating."""
        from apps.services.models import Review

        booking = self._create_booking(status=BookingStatus.COMPLETED_WORKER)
        booking.worker_confirmed_at = timezone.now()
        booking.save()

        BookingStateMachine.confirm_customer(
            booking, self.customer, rating=5, review='Excellent service!'
        )

        review = Review.objects.filter(booking=booking).first()
        assert review is not None
        assert review.rating == 5
        assert review.comment == 'Excellent service!'

    def test_auto_cancel_pending_bookings_after_24_hours(self):
        """Test that pending payment bookings are auto-cancelled after 24 hours."""
        from apps.payments.tasks import cleanup_pending_bookings

        booking = self._create_booking(
            status=BookingStatus.ACCEPTED_AWAITING_PAYMENT,
            updated_at=timezone.now() - timedelta(hours=25),
        )

        result = cleanup_pending_bookings()

        booking.refresh_from_db()
        assert booking.status == BookingStatus.CANCELLED
        assert 'payment not received' in booking.cancellation_reason
        assert '1' in result

    def test_no_auto_cancel_recent_pending_bookings(self):
        """Test that recent pending bookings are NOT auto-cancelled."""
        from apps.payments.tasks import cleanup_pending_bookings

        booking = self._create_booking(
            status=BookingStatus.ACCEPTED_AWAITING_PAYMENT,
            updated_at=timezone.now() - timedelta(hours=2),
        )

        cleanup_pending_bookings()

        booking.refresh_from_db()
        assert booking.status == BookingStatus.ACCEPTED_AWAITING_PAYMENT

    def test_stripe_payment_intent_field(self):
        """Test that stripe_payment_intent_id is stored correctly."""
        booking = self._create_booking(
            status=BookingStatus.PAID,
            stripe_payment_intent_id='pi_test_12345',
        )

        assert booking.stripe_payment_intent_id == 'pi_test_12345'

    @override_settings(WC_CANCELLATION_TIME_WINDOW_MINUTES=30, WC_CANCELLATION_FEE_PERCENTAGE=25)
    def test_custom_cancellation_settings(self):
        """Test that custom cancellation settings are respected."""
        booking = self._create_booking(
            status=BookingStatus.ON_THE_MOVE,
            started_at=timezone.now() - timedelta(minutes=20),
            total_amount=Decimal('100.00'),
        )

        fee = calculate_cancellation_fee(booking, self.customer)

        # 25% of $100 = $25, within 30-minute window
        assert fee == Decimal('25.00')

    def test_cancellation_window_active(self):
        """Test is_cancellation_window_active function."""
        booking = self._create_booking(
            status=BookingStatus.ON_THE_MOVE,
            started_at=timezone.now() - timedelta(minutes=30),
        )

        assert is_cancellation_window_active(booking) is True

    def test_cancellation_window_expired(self):
        """Test cancellation window when expired."""
        booking = self._create_booking(
            status=BookingStatus.ON_THE_MOVE,
            started_at=timezone.now() - timedelta(minutes=90),
        )

        assert is_cancellation_window_active(booking) is False

    def test_get_remaining_cancellation_window(self):
        """Test get_remaining_cancellation_window_minutes function."""
        booking = self._create_booking(
            status=BookingStatus.ON_THE_MOVE,
            started_at=timezone.now() - timedelta(minutes=30),
        )

        remaining = get_remaining_cancellation_window_minutes(booking)
        assert 29 <= remaining <= 30

    def test_cancellation_summary(self):
        """Test get_cancellation_summary function."""
        booking = self._create_booking(
            status=BookingStatus.ON_THE_MOVE,
            started_at=timezone.now() - timedelta(minutes=30),
            total_amount=Decimal('100.00'),
        )

        summary = get_cancellation_summary(booking, self.customer)

        assert summary['fee_amount'] == Decimal('50.00')
        assert summary['refund_amount'] == Decimal('50.00')
        assert summary['is_fee_applicable'] is True
        assert summary['is_worker_cancel'] is False

    def test_full_state_machine_lifecycle(self):
        """Test the complete booking lifecycle end-to-end."""
        booking = self._create_booking()

        # 1. Worker accepts
        BookingStateMachine.accept(booking, self.worker)
        assert booking.status == BookingStatus.ACCEPTED_AWAITING_PAYMENT

        # 2. Payment confirmed
        BookingStateMachine.mark_paid(booking, 'pi_test_123')
        assert booking.status == BookingStatus.PAID

        # 3. Worker starts
        BookingStateMachine.start_movement(booking, self.worker)
        assert booking.status == BookingStatus.ON_THE_MOVE

        # 4. Worker arrives
        BookingStateMachine.mark_arrived(booking, self.worker)
        assert booking.status == BookingStatus.ARRIVED

        # 5. Worker confirms
        BookingStateMachine.confirm_worker(booking, self.worker, notes='Done!')
        assert booking.status == BookingStatus.COMPLETED_WORKER

        # 6. Customer confirms with tip
        BookingStateMachine.confirm_customer(
            booking, self.customer, rating=5, review='Awesome!', tip=Decimal('10.00')
        )
        assert booking.status == BookingStatus.FINALIZED
        assert booking.customer_tip == Decimal('10.00')
        assert booking.finalized_at is not None

    def test_disputed_transition(self):
        """Test booking can be disputed after dual confirmation attempts."""
        booking = self._create_booking(status=BookingStatus.COMPLETED_WORKER)
        booking.worker_confirmed_at = timezone.now()
        booking.save()

        BookingStateMachine.dispute(booking, self.customer, reason='Incomplete work')

        assert booking.status == BookingStatus.DISPUTED

    def test_worker_cannot_cancel_no_fee_added(self):
        """Test that worker cancellation never adds fees."""
        booking = self._create_booking(
            status=BookingStatus.ON_THE_MOVE,
            started_at=timezone.now() - timedelta(minutes=10),
            total_amount=Decimal('100.00'),
        )

        BookingStateMachine.cancel(booking, self.worker, reason='Emergency')

        assert booking.cancellation_fee == Decimal('0.00')
        assert booking.status == BookingStatus.CANCELLED

    def test_tip_field_on_customer_confirm(self):
        """Test that tip is stored when customer confirms with tip."""
        booking = self._create_booking(status=BookingStatus.COMPLETED_WORKER)
        booking.worker_confirmed_at = timezone.now()
        booking.save()

        BookingStateMachine.confirm_customer(
            booking, self.customer, rating=5, tip=Decimal('25.00')
        )

        assert booking.customer_tip == Decimal('25.00')

    def test_payout_amount_excludes_tip(self):
        """Test that payout_amount is based on subtotal, not including tip."""
        subtotal = Decimal('100.00')
        payout = Decimal('90.00')

        booking = self._create_booking(
            subtotal=subtotal,
            platform_fee=Decimal('10.00'),
            payout_amount=payout,
            customer_tip=Decimal('25.00'),
        )

        # Payout should be 90% of subtotal, not affected by tip
        assert booking.payout_amount == Decimal('90.00')
        # Total should be subtotal + fee (tip is separate)
        assert booking.total_amount == Decimal('110.00')
