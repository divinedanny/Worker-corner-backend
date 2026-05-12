from django.urls import path
from .views import (
    ChatMessageListView,
    ChatThreadDetailView,
    ChatThreadListView,
    MarkMessageReadView,
    MarkThreadReadView,
    UnreadBadgeView,
)

urlpatterns = [
    path('threads/', ChatThreadListView.as_view(), name='chat-threads'),
    path('threads/<str:pk>/', ChatThreadDetailView.as_view(), name='chat-thread-detail'),
    path('threads/<str:pk>/messages/', ChatMessageListView.as_view(), name='chat-messages'),
    path('threads/<str:pk>/read/', MarkThreadReadView.as_view(), name='chat-thread-read'),
    path('messages/<str:pk>/read/', MarkMessageReadView.as_view(), name='chat-message-read'),
    path('unread-badge/', UnreadBadgeView.as_view(), name='chat-unread-badge'),
]
