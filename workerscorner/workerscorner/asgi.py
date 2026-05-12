"""
ASGI configuration for WorkersCorner.

Exposes the ASGI callable and configures Django Channels for
WebSocket support with JWT authentication via query string.
"""

import os

from channels.routing import ProtocolTypeRouter, URLRouter
from channels.auth import AuthMiddlewareStack
from django.core.asgi import get_asgi_application
from django.urls import path

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'workerscorner.settings')

# Ensure Django is initialized before importing consumers
django_asgi_app = get_asgi_application()

# Import consumer after Django initialization
from apps.chat.consumers import ChatConsumer  # noqa: E402


class JWTQueryParamMiddleware:
    """
    Middleware to extract JWT token from WebSocket query string
    and populate scope['user'] for AuthMiddlewareStack.
    """

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        from urllib.parse import parse_qs
        from django.conf import settings
        import jwt
        from jwt.exceptions import InvalidTokenError
        from apps.users.models import User

        # Extract token from query string
        query_string = scope.get('query_string', b'').decode('utf-8')
        query_params = parse_qs(query_string)
        token = query_params.get('token', [None])[0]

        if token:
            try:
                payload = jwt.decode(
                    token,
                    settings.SECRET_KEY,
                    algorithms=['HS256'],
                    options={'verify_exp': True}
                )
                user_id = payload.get('sub') or payload.get('user_id')

                if user_id:
                    try:
                        user = await self._get_user(user_id)
                        scope['user'] = user
                    except User.DoesNotExist:
                        scope['user'] = None
                else:
                    scope['user'] = None
            except (InvalidTokenError, Exception):
                scope['user'] = None
        else:
            scope['user'] = None

        return await self.inner(scope, receive, send)

    @staticmethod
    async def _get_user(user_id):
        """Async helper to fetch user by ID."""
        from channels.db import database_sync_to_async
        from apps.users.models import User

        @database_sync_to_async
        def _fetch():
            return User.objects.get(id=user_id, is_active=True)

        return await _fetch()


application = ProtocolTypeRouter({
    'http': django_asgi_app,
    'websocket': JWTQueryParamMiddleware(
        URLRouter([
            path('ws/chat/<uuid:thread_id>/', ChatConsumer.as_asgi()),
        ])
    ),
})
