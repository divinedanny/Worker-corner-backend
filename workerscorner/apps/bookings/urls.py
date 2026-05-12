from django.urls import path
from .views import (
    BookingAcceptView,
    BookingCancelView,
    BookingCancellationPreviewView,
    BookingCompletionStatusView,
    BookingConfirmCustomerView,
    BookingConfirmWorkerView,
    BookingDetailView,
    BookingListCreateView,
    BookingPaymentConfirmView,
    BookingPaymentIntentView,
    BookingStatusUpdateView,
)

urlpatterns = [
    path('', BookingListCreateView.as_view(), name='booking-list-create'),
    path('<str:pk>/', BookingDetailView.as_view(), name='booking-detail'),
    path('<str:pk>/accept/', BookingAcceptView.as_view(), name='booking-accept'),
    path('<str:pk>/movement/', BookingStatusUpdateView.as_view(), name='booking-status'),
    path('<str:pk>/confirm-worker/', BookingConfirmWorkerView.as_view(), name='booking-confirm-worker'),
    path('<str:pk>/confirm-customer/', BookingConfirmCustomerView.as_view(), name='booking-confirm-customer'),
    path('<str:pk>/completion-status/', BookingCompletionStatusView.as_view(), name='booking-completion-status'),
    path('<str:pk>/cancel/', BookingCancelView.as_view(), name='booking-cancel'),
    path('<str:pk>/cancel-preview/', BookingCancellationPreviewView.as_view(), name='booking-cancel-preview'),
    path('<str:pk>/payment-intent/', BookingPaymentIntentView.as_view(), name='booking-payment-intent'),
    path('<str:pk>/confirm-payment/', BookingPaymentConfirmView.as_view(), name='booking-confirm-payment'),
]
