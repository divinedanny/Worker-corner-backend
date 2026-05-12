"""
Bookings model for WorkersCorner.

Implements a full booking state machine with dual confirmation,
cancellation fee logic, escrow payment tracking, and financial fields.
"""

import uuid
from decimal import Decimal

from django.conf import settings
from django.contrib.gis.db import models as gis_models
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.services.models import PriceType


class BookingStatus(models.TextChoices):
    """Booking lifecycle status choices."""
    PENDING_ACCEPTANCE = 'PENDING_ACCEPTANCE', _('Pending Acceptance')
    ACCEPTED_AWAITING_PAYMENT = 'ACCEPTED_AWAITING_PAYMENT', _('Accepted - Awaiting Payment')
    PAID = 'PAID', _('Paid')
    ON_THE_MOVE = 'ON_THE_MOVE', _('On The Move')
    ARRIVED = 'ARRIVED', _('Arrived')
    COMPLETED_WORKER = 'COMPLETED_WORKER', _('Completed - Worker Confirmed')
    COMPLETED_CUSTOMER = 'COMPLETED_CUSTOMER', _('Completed - Customer Confirmed')
    FINALIZED = 'FINALIZED', _('Finalized')
    CANCELLED = 'CANCELLED', _('Cancelled')
    DISPUTED = 'DISPUTED', _('Disputed')


class Booking(models.Model):
    """
    Booking model with full state machine.

    States:
    PENDING_ACCEPTANCE -> ACCEPTED_AWAITING_PAYMENT -> PAID -> ON_THE_MOVE
    -> ARRIVED -> [COMPLETED_WORKER + COMPLETED_CUSTOMER] -> FINALIZED

    Cancellation can occur at any point before FINALIZED with fee logic.
    Escrow: Stripe PaymentIntent with manual capture holds funds until finalized.
    """

    # Primary key
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text=_('Unique identifier for the booking.')
    )

    # Relationships
    customer = models.ForeignKey(
        'users.User',
        on_delete=models.PROTECT,
        related_name='customer_bookings',
        help_text=_('Customer who booked the service.')
    )
    worker = models.ForeignKey(
        'users.User',
        on_delete=models.PROTECT,
        related_name='worker_bookings',
        limit_choices_to={'role__in': ['PROVIDER', 'INDIVIDUAL']},
        help_text=_('Provider or Individual performing the service.')
    )
    service = models.ForeignKey(
        'services.Service',
        on_delete=models.PROTECT,
        related_name='bookings',
        help_text=_('The service being booked.')
    )

    # Status
    status = models.CharField(
        max_length=30,
        choices=BookingStatus.choices,
        default=BookingStatus.PENDING_ACCEPTANCE,
        db_index=True,
        help_text=_('Current booking status.')
    )

    # Duration
    duration = models.PositiveIntegerField(
        help_text=_('Duration value (e.g., 2 hours, 3 days).')
    )
    duration_type = models.CharField(
        max_length=20,
        choices=PriceType.choices,
        default=PriceType.HOURLY,
        help_text=_('Duration unit matching service price_type.')
    )

    # Location
    location_coords = gis_models.PointField(
        srid=4326,
        geography=True,
        help_text=_('Service delivery location coordinates.')
    )
    location_address = models.CharField(
        max_length=500,
        blank=True,
        help_text=_('Human-readable address for the service location.')
    )

    # Financial fields
    subtotal = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text=_('Subtotal before platform fee (rate * duration).')
    )
    platform_fee = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text=_('Platform fee (10%% of subtotal).')
    )
    total_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
        help_text=_('Total amount including platform fee.')
    )
    payout_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text=_('Amount worker receives (90%% of subtotal).')
    )
    stripe_payment_intent_id = models.CharField(
        max_length=255,
        blank=True,
        db_index=True,
        help_text=_('Stripe PaymentIntent ID for escrow.')
    )
    customer_tip = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text=_('Optional tip from customer.')
    )

    # Cancellation fields
    cancellation_fee = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text=_('Cancellation fee applied (if any).')
    )
    cancellation_reason = models.TextField(
        blank=True,
        help_text=_('Reason for cancellation.')
    )
    cancelled_by = models.ForeignKey(
        'users.User',
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='cancelled_bookings',
        help_text=_('User who cancelled the booking.')
    )

    # Dual confirmation fields
    customer_confirmation_notes = models.TextField(
        blank=True,
        help_text=_('Notes from customer upon completion confirmation.')
    )
    worker_confirmation_notes = models.TextField(
        blank=True,
        help_text=_('Notes from worker upon completion confirmation.')
    )
    customer_confirmed_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text=_('When customer confirmed completion.')
    )
    worker_confirmed_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text=_('When worker confirmed completion.')
    )

    # Rating fields
    customer_rating = models.PositiveSmallIntegerField(
        blank=True,
        null=True,
        validators=[MinValueValidator(1)],
        help_text=_('Customer rating (1-5).')
    )
    customer_review = models.TextField(
        blank=True,
        help_text=_('Customer review text.')
    )

    # Extra charges flag (removed for PRIMARY classification)
    has_extra_charges = models.BooleanField(
        default=False,
        help_text=_('Whether extra charges were applied.')
    )

    # Timestamps
    scheduled_time = models.DateTimeField(
        help_text=_('Scheduled start time for the service.')
    )
    started_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text=_('When the worker started (ON_THE_MOVE).')
    )
    arrived_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text=_('When the worker arrived.')
    )
    completed_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text=_('When both parties confirmed completion.')
    )
    cancelled_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text=_('When the booking was cancelled.')
    )
    finalized_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text=_('When booking was finalized and payment released.')
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'bookings'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['customer', 'status']),
            models.Index(fields=['worker', 'status']),
            models.Index(fields=['status', 'created_at']),
            models.Index(fields=['scheduled_time']),
            models.Index(fields=['stripe_payment_intent_id']),
            models.Index(fields=['finalized_at']),
        ]
        verbose_name = _('booking')
        verbose_name_plural = _('bookings')

    def __str__(self) -> str:
        return f'Booking {self.id} ({self.status})'

    # ── State Machine ──────────────────────────────────────────────

    ALLOWED_TRANSITIONS = {
        'PENDING_ACCEPTANCE': ['ACCEPTED_AWAITING_PAYMENT', 'CANCELLED'],
        'ACCEPTED_AWAITING_PAYMENT': ['PAID', 'CANCELLED'],
        'PAID': ['ON_THE_MOVE', 'CANCELLED'],
        'ON_THE_MOVE': ['ARRIVED', 'CANCELLED'],
        'ARRIVED': ['COMPLETED_WORKER'],
        'COMPLETED_WORKER': ['COMPLETED_CUSTOMER', 'FINALIZED'],
        'COMPLETED_CUSTOMER': ['COMPLETED_WORKER', 'FINALIZED'],
        'FINALIZED': [],  # Terminal state
        'CANCELLED': [],  # Terminal state
        'DISPUTED': ['FINALIZED', 'CANCELLED'],
    }

    def can_transition_to(self, new_status: str) -> bool:
        """Validate state machine transitions."""
        return new_status in self.ALLOWED_TRANSITIONS.get(self.status, [])

    def is_finalized(self) -> bool:
        """Check if booking is finalized."""
        return self.status == BookingStatus.FINALIZED

    def is_cancelled(self) -> bool:
        """Check if booking is cancelled."""
        return self.status == BookingStatus.CANCELLED

    # ── Confirmation properties ────────────────────────────────────

    @property
    def is_confirmed_by_customer(self) -> bool:
        """Check if customer has confirmed completion."""
        return self.status == BookingStatus.COMPLETED_CUSTOMER or \
               (self.customer_confirmed_at is not None and self.status == BookingStatus.FINALIZED)

    @property
    def is_confirmed_by_worker(self) -> bool:
        """Check if worker has confirmed completion."""
        return self.status == BookingStatus.COMPLETED_WORKER or \
               (self.worker_confirmed_at is not None and self.status == BookingStatus.FINALIZED)

    @property
    def is_fully_confirmed(self) -> bool:
        """Check if both parties have confirmed."""
        return self.customer_confirmed_at is not None and self.worker_confirmed_at is not None

    @property
    def can_cancel(self) -> bool:
        """Check if booking can still be cancelled."""
        return self.status not in (
            BookingStatus.FINALIZED,
            BookingStatus.CANCELLED,
            BookingStatus.COMPLETED_WORKER,
            BookingStatus.COMPLETED_CUSTOMER,
            BookingStatus.DISPUTED,
        )

    # ─-- Extra charges eligibility ─────────────────────────────────

    @property
    def can_have_extra_charges(self) -> bool:
        """
        Check if extra charges can be applied.
        Extra charges are REMOVED for PRIMARY classification bookings.
        """
        if not self.worker.classification:
            return True
        return self.worker.classification != 'PRIMARY'

    # ── Cancellation fee logic ─────────────────────────────────────

    def calculate_cancellation_fee(self) -> Decimal:
        """
        Calculate cancellation fee based on:
        - If < 60 minutes before scheduled_time and status >= ON_THE_MOVE: 50% penalty
        - Otherwise: no fee
        """
        if self.status == BookingStatus.CANCELLED:
            return Decimal('0.00')

        now = timezone.now()
        time_until_scheduled = self.scheduled_time - now
        minutes_until = time_until_scheduled.total_seconds() / 60

        time_window = getattr(settings, 'WC_CANCELLATION_TIME_WINDOW_MINUTES', 60)
        fee_percentage = getattr(settings, 'WC_CANCELLATION_FEE_PERCENTAGE', 50)

        if minutes_until <= time_window and self.status in (
            BookingStatus.ON_THE_MOVE,
            BookingStatus.ARRIVED,
        ):
            return (self.total_amount * Decimal(fee_percentage) / Decimal(100)).quantize(Decimal('0.01'))

        return Decimal('0.00')

    # ── Financial calculations ─────────────────────────────────────

    def calculate_pricing(self, rate: Decimal = None) -> dict:
        """
        Calculate all pricing fields based on rate and duration.
        Returns dict with subtotal, platform_fee, total_amount, payout_amount.
        """
        if rate is None:
            rate = self.service.rate

        subtotal = Decimal(self.duration) * Decimal(rate)
        platform_fee_rate = Decimal('0.10')  # 10% platform fee
        worker_rate = Decimal('0.90')  # 90% to worker

        platform_fee = (subtotal * platform_fee_rate).quantize(Decimal('0.01'))
        total_amount = (subtotal + platform_fee).quantize(Decimal('0.01'))
        payout_amount = (subtotal * worker_rate).quantize(Decimal('0.01'))

        return {
            'subtotal': subtotal,
            'platform_fee': platform_fee,
            'total_amount': total_amount,
            'payout_amount': payout_amount,
        }

    def apply_pricing(self, rate: Decimal = None) -> None:
        """Calculate and save pricing fields."""
        pricing = self.calculate_pricing(rate)
        self.subtotal = pricing['subtotal']
        self.platform_fee = pricing['platform_fee']
        self.total_amount = pricing['total_amount']
        self.payout_amount = pricing['payout_amount']
