"""
Serializers for the Payments app.

Handles Stripe PaymentIntent creation, debt settlement,
payout records, and financial ledger queries.
"""

from rest_framework import serializers

from .models import Payout, Transaction


class PaymentIntentSerializer(serializers.Serializer):
    """Serializer for creating a Stripe PaymentIntent."""

    booking_id = serializers.UUIDField(required=True)
    payment_method_id = serializers.CharField(
        required=True, help_text='Stripe PaymentMethod ID'
    )


class PaymentIntentResponseSerializer(serializers.Serializer):
    """Serializer for PaymentIntent response."""

    client_secret = serializers.CharField()
    payment_intent_id = serializers.CharField()
    status = serializers.CharField()


class ConfirmPaymentSerializer(serializers.Serializer):
    """Serializer for confirming payment."""

    booking_id = serializers.UUIDField(required=True)
    payment_intent_id = serializers.CharField(required=True)


class SettleDebtSerializer(serializers.Serializer):
    """Serializer for settling outstanding balance."""

    payment_method_id = serializers.CharField(required=True)


class TransactionSerializer(serializers.ModelSerializer):
    """Serializer for reading transactions."""

    user_name = serializers.CharField(source='user.full_name', read_only=True)
    user_email = serializers.CharField(source='user.email', read_only=True)

    class Meta:
        model = Transaction
        fields = [
            'id', 'booking', 'user', 'user_name', 'user_email',
            'stripe_payment_intent_id',
            'transaction_type', 'status', 'amount', 'currency',
            'description', 'metadata', 'created_at', 'updated_at',
        ]
        read_only_fields = fields


class PayoutSerializer(serializers.ModelSerializer):
    """Serializer for reading payouts."""

    recipient_name = serializers.CharField(source='recipient.full_name', read_only=True)

    class Meta:
        model = Payout
        fields = [
            'id', 'recipient', 'recipient_name', 'stripe_transfer_id',
            'amount', 'currency', 'status', 'period_start',
            'period_end', 'description', 'completed_at',
            'created_at', 'updated_at',
        ]
        read_only_fields = fields


class EarningsSummarySerializer(serializers.Serializer):
    """Serializer for earnings summary response."""

    total_earnings = serializers.DecimalField(max_digits=12, decimal_places=2)
    total_tips = serializers.DecimalField(max_digits=12, decimal_places=2)
    pending_payouts = serializers.DecimalField(max_digits=12, decimal_places=2)
    completed_payouts = serializers.DecimalField(max_digits=12, decimal_places=2)
    currency = serializers.CharField()
    period_start = serializers.DateTimeField()
    period_end = serializers.DateTimeField()
    booking_count = serializers.IntegerField()


class LedgerQuerySerializer(serializers.Serializer):
    """Serializer for querying the financial ledger."""

    entry_type = serializers.ChoiceField(
        choices=Transaction.TransactionType.choices,
        required=False,
    )
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    limit = serializers.IntegerField(min_value=1, max_value=500, required=False, default=50)
