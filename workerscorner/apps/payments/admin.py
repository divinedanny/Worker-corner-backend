"""
Admin configuration for the Payments app.
"""

from django.contrib import admin

from .models import FinancialLedger, Payout, Transaction


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'transaction_type', 'status', 'amount', 'currency',
        'user', 'booking', 'stripe_payment_intent_id', 'created_at',
    ]
    list_filter = ['transaction_type', 'status', 'currency', 'created_at']
    search_fields = ['id', 'stripe_payment_intent_id', 'description', 'user__email']
    readonly_fields = ['id', 'created_at', 'updated_at']
    ordering = ['-created_at']


@admin.register(Payout)
class PayoutAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'recipient', 'amount', 'currency', 'status',
        'stripe_transfer_id', 'completed_at', 'created_at',
    ]
    list_filter = ['status', 'currency', 'created_at']
    search_fields = ['id', 'stripe_transfer_id', 'recipient__email']
    readonly_fields = ['id', 'created_at', 'updated_at']
    ordering = ['-created_at']


@admin.register(FinancialLedger)
class FinancialLedgerAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'entry_type', 'debit', 'credit', 'balance',
        'booking', 'created_at',
    ]
    list_filter = ['entry_type', 'created_at']
    search_fields = ['id', 'description']
    readonly_fields = ['id', 'created_at']
    ordering = ['-created_at']
