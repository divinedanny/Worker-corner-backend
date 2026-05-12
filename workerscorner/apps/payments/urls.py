from django.urls import path
from .views import (
    ConfirmPaymentView,
    EarningsView,
    LedgerView,
    PaymentIntentView,
    PayoutListView,
    SettleDebtView,
    StripeWebhookView,
)

urlpatterns = [
    path('intent/', PaymentIntentView.as_view(), name='payment-intent'),
    path('confirm/', ConfirmPaymentView.as_view(), name='payment-confirm'),
    path('settle-debt/', SettleDebtView.as_view(), name='payment-settle-debt'),
    path('earnings/', EarningsView.as_view(), name='payment-earnings'),
    path('ledger/', LedgerView.as_view(), name='payment-ledger'),
    path('payouts/', PayoutListView.as_view(), name='payment-payouts'),
    path('webhook/', StripeWebhookView.as_view(), name='payment-webhook'),
]
