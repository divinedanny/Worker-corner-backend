"""
Payments model for WorkersCorner.

Tracks Stripe PaymentIntents for escrow, settlement transactions,
payout records for talent earnings, and financial ledger entries.
"""

import uuid
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _


class TransactionType(models.TextChoices):
    """Transaction type choices."""
    ESCROW_HOLD = 'ESCROW_HOLD', _('Escrow Hold')
    ESCROW_RELEASE = 'ESCROW_RELEASE', _('Escrow Release')
    SETTLEMENT = 'SETTLEMENT', _('Settlement')
    DEBT_PAYMENT = 'DEBT_PAYMENT', _('Debt Payment')
    PAYOUT = 'PAYOUT', _('Payout')
    REFUND = 'REFUND', _('Refund')
    CANCELLATION_FEE = 'CANCELLATION_FEE', _('Cancellation Fee')
    PLATFORM_FEE = 'PLATFORM_FEE', _('Platform Fee')
    TIP = 'TIP', _('Customer Tip')


class TransactionStatus(models.TextChoices):
    """Transaction status choices."""
    PENDING = 'PENDING', _('Pending')
    COMPLETED = 'COMPLETED', _('Completed')
    FAILED = 'FAILED', _('Failed')
    REFUNDED = 'REFUNDED', _('Refunded')


class Transaction(models.Model):
    """
    Financial transaction record.

    Links to Stripe PaymentIntents and tracks all money movement
    through the platform: escrow holds, captures, payouts, refunds,
    cancellation fees, tips, and debt settlements.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    booking = models.ForeignKey(
        'bookings.Booking',
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name='transactions',
        help_text=_('Related booking (if applicable).')
    )
    user = models.ForeignKey(
        'users.User',
        on_delete=models.PROTECT,
        related_name='transactions',
        help_text=_('User associated with the transaction.')
    )
    stripe_payment_intent_id = models.CharField(
        max_length=255,
        blank=True,
        db_index=True,
        help_text=_('Stripe PaymentIntent/Transfer ID.')
    )
    transaction_type = models.CharField(
        max_length=30,
        choices=TransactionType.choices,
        help_text=_('Type of transaction.')
    )
    status = models.CharField(
        max_length=20,
        choices=TransactionStatus.choices,
        default=TransactionStatus.PENDING,
        db_index=True,
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text=_('Transaction amount.')
    )
    currency = models.CharField(
        max_length=3,
        default='USD',
        help_text=_('ISO 4217 currency code.')
    )
    description = models.CharField(
        max_length=500,
        blank=True,
        help_text=_('Transaction description.')
    )
    metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text=_('Additional transaction metadata.')
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'transactions'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'transaction_type', 'status']),
            models.Index(fields=['stripe_payment_intent_id']),
            models.Index(fields=['booking', 'transaction_type']),
            models.Index(fields=['transaction_type', 'created_at']),
            models.Index(fields=['status', 'created_at']),
        ]
        verbose_name = _('transaction')
        verbose_name_plural = _('transactions')

    def __str__(self) -> str:
        return f'{self.transaction_type} {self.amount} ({self.status})'


class Payout(models.Model):
    """
    Payout record for talent earnings.

    Tracks scheduled and completed payouts to providers/individuals.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    recipient = models.ForeignKey(
        'users.User',
        on_delete=models.PROTECT,
        related_name='payouts',
        limit_choices_to={'role__in': ['PROVIDER', 'INDIVIDUAL']},
        help_text=_('Talent receiving the payout.')
    )
    stripe_transfer_id = models.CharField(
        max_length=255,
        blank=True,
        db_index=True,
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    currency = models.CharField(max_length=3, default='USD')
    status = models.CharField(
        max_length=20,
        choices=TransactionStatus.choices,
        default=TransactionStatus.PENDING,
    )
    period_start = models.DateTimeField(
        help_text=_('Start of the earnings period.')
    )
    period_end = models.DateTimeField(
        help_text=_('End of the earnings period.')
    )
    description = models.CharField(max_length=500, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    completed_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'payouts'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['recipient', 'status']),
            models.Index(fields=['period_start', 'period_end']),
        ]
        verbose_name = _('payout')
        verbose_name_plural = _('payouts')

    def __str__(self) -> str:
        return f'Payout {self.amount} to {self.recipient.email} ({self.status})'


class FinancialLedger(models.Model):
    """
    Financial ledger entry for platform-level accounting.

    Tracks all financial movements for admin reporting and reconciliation.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    booking = models.ForeignKey(
        'bookings.Booking',
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='ledger_entries',
        help_text=_('Related booking.')
    )
    transaction = models.ForeignKey(
        Transaction,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='ledger_entries',
        help_text=_('Related transaction.')
    )
    entry_type = models.CharField(
        max_length=30,
        choices=TransactionType.choices,
        db_index=True,
    )
    debit = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text=_('Debit amount (money in).')
    )
    credit = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text=_('Credit amount (money out).')
    )
    balance = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        help_text=_('Running balance after this entry.')
    )
    description = models.CharField(max_length=500, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'financial_ledger'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['entry_type', 'created_at']),
            models.Index(fields=['booking']),
        ]
        verbose_name = _('ledger entry')
        verbose_name_plural = _('ledger entries')

    def __str__(self) -> str:
        return f'{self.entry_type} D:{self.debit} C:{self.credit} Bal:{self.balance}'
