"""
WebSocket routing configuration for the Chat app.

Maps WebSocket URLs to consumers.
"""

from django.urls import re_path
from .consumers import ChatConsumer

websocket_urlpatterns = [
    re_path(r'ws/chat/(?P<thread_id>[0-9a-f-]+)/$', ChatConsumer.as_asgi()),
]
