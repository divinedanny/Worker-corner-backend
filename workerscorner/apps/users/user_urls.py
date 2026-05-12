"""
Additional user URL configuration (used by workerscorner/urls.py).
These routes are mounted under /api/v1/users/
"""
from django.urls import path

from .views import (
    AIProfileGenerateView,
    AIProfessionSuggestView,
    AvailableProvidersView,
    GetMeView,
    MarkNotificationReadView,
    NotificationListView,
    ProfileCompleteView,
    ProfileDocumentsView,
    RelocationRequestView,
    SelectProviderView,
    UnreadNotificationCountView,
    UpdateMeView,
    UserLocationUpdateView,
    WorkerReviewsView,
)

urlpatterns = [
    path('me/', GetMeView.as_view(), name='users-me-alt'),
    path('me/update/', UpdateMeView.as_view(), name='users-me-update-alt'),
    path('location/', UserLocationUpdateView.as_view(), name='user-location-update'),
    path('generate-profile/', AIProfileGenerateView.as_view(), name='user-generate-profile'),
    path('ai/suggest-professions/', AIProfessionSuggestView.as_view(), name='admin-ai-suggest-professions'),
    path('profile/complete/', ProfileCompleteView.as_view(), name='profile-complete-alt'),
    path('profile/documents/', ProfileDocumentsView.as_view(), name='profile-documents-alt'),
    path('providers/available/', AvailableProvidersView.as_view(), name='available-providers-alt'),
    path('select-provider/', SelectProviderView.as_view(), name='select-provider-alt'),
    path('relocate/', RelocationRequestView.as_view(), name='relocation-request-alt'),
    path('notifications/', NotificationListView.as_view(), name='notification-list-alt'),
    path('notifications/unread-count/', UnreadNotificationCountView.as_view(), name='notification-unread-count-alt'),
    path('notifications/<uuid:pk>/read/', MarkNotificationReadView.as_view(), name='notification-mark-read-alt'),
    path('<uuid:pk>/reviews/', WorkerReviewsView.as_view(), name='worker-reviews'),
]
