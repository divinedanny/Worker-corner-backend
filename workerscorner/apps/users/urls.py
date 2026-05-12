"""
URL configuration for authentication and user endpoints.
"""

from django.urls import path

from .views import (
    AvailableProvidersView,
    FCMTokenView,
    ForgotPasswordView,
    GetMeView,
    LoginView,
    MarkNotificationReadView,
    MeetingAttendView,
    MeetingCancelAdminView,
    MeetingListAdminView,
    MeetingListProviderView,
    NotificationListView,
    ProfileCompleteView,
    ProfileDocumentsView,
    RegisterView,
    RelocationRequestView,
    ResetPasswordView,
    SelectProviderView,
    UnreadNotificationCountView,
    UpdateMeView,
)

urlpatterns = [
    # Authentication
    path('register/', RegisterView.as_view(), name='auth-register'),
    path('login/', LoginView.as_view(), name='auth-login'),
    path('forgot-password/', ForgotPasswordView.as_view(), name='auth-forgot-password'),
    path('reset-password/', ResetPasswordView.as_view(), name='auth-reset-password'),

    # User profile
    path('me/', GetMeView.as_view(), name='users-me'),
    path('me/update/', UpdateMeView.as_view(), name='users-me-update'),

    # Profile completion & documents
    path('profile/complete/', ProfileCompleteView.as_view(), name='profile-complete'),
    path('profile/documents/', ProfileDocumentsView.as_view(), name='profile-documents'),

    # Provider selection
    path('providers/available/', AvailableProvidersView.as_view(), name='available-providers'),
    path('select-provider/', SelectProviderView.as_view(), name='select-provider'),

    # Relocation
    path('relocate/', RelocationRequestView.as_view(), name='relocation-request'),

    # Notifications
    path('notifications/', NotificationListView.as_view(), name='notification-list'),
    path('notifications/unread-count/', UnreadNotificationCountView.as_view(), name='notification-unread-count'),
    path('notifications/<uuid:pk>/read/', MarkNotificationReadView.as_view(), name='notification-mark-read'),

    # FCM Token Management
    path('fcm-token/', FCMTokenView.as_view(), name='fcm-token'),

    # Provider Meetings
    path('meetings/', MeetingListProviderView.as_view(), name='provider-meetings'),
    path('meetings/<uuid:pk>/attend/', MeetingAttendView.as_view(), name='meeting-attend'),

    # Admin Meetings
    path('admin/meetings/', MeetingListAdminView.as_view(), name='admin-meetings'),
    path('admin/meetings/<uuid:pk>/cancel/', MeetingCancelAdminView.as_view(), name='admin-meeting-cancel'),
]
