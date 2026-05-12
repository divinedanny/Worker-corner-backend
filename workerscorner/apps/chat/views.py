"""
Views for the Chat app.

Handles thread listing, message history, read receipt updates,
and thread-level marking as read.
"""

import logging

from django.db.models import Q
from django.utils import timezone
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import permissions, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.users.models import UserRole

from .models import ChatMessage, ChatThread
from .serializers import (
    ChatMessageSerializer,
    ChatThreadSerializer,
    CreateThreadSerializer,
    SendMessageSerializer,
)
from .utils import (
    get_threads_with_unread,
    get_unread_badge_data,
    mark_thread_as_read,
)

logger = logging.getLogger(__name__)


class StandardPagination(PageNumberPagination):
    """Standard pagination for chat messages (20 per page)."""
    page_size = 20
    page_size_query_param = 'limit'
    max_page_size = 100


class ChatThreadListView(APIView):
    """
    GET /api/v1/chat/threads/

    Returns all threads where user is participant.
    Each thread includes: threadId, participant info, unreadCount,
    lastMessage, lastMessageTime. Sorted by most recent message.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='List chat threads for current user with unread counts.',
        responses={200: ChatThreadSerializer(many=True)}
    )
    def get(self, request: Request) -> Response:
        """List threads where user is a participant with unread counts."""
        threads_data = get_threads_with_unread(request.user)
        return Response({
            'threads': threads_data,
            'totalUnread': sum(t['unreadCount'] for t in threads_data)
        }, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_description='Create a new chat thread.',
        request_body=CreateThreadSerializer,
        responses={201: ChatThreadSerializer}
    )
    def post(self, request: Request) -> Response:
        """Create a new chat thread."""
        serializer = CreateThreadSerializer(
            data=request.data,
            context={'request': request}
        )
        serializer.is_valid(raise_exception=True)
        thread = serializer.save()

        return Response(
            ChatThreadSerializer(thread, context={'request': request}).data,
            status=status.HTTP_201_CREATED
        )


class ChatThreadDetailView(APIView):
    """
    GET /api/v1/chat/threads/<id>/
    DELETE /api/v1/chat/threads/<id>/

    Retrieve or deactivate a chat thread.
    """
    permission_classes = [permissions.IsAuthenticated]

    def _can_access(self, thread: ChatThread, user) -> bool:
        """Check if user is a participant in the thread."""
        return thread.participants.filter(id=user.id).exists()

    @swagger_auto_schema(
        operation_description='Get chat thread details.',
        responses={200: ChatThreadSerializer, 404: 'Not found'}
    )
    def get(self, request: Request, pk: str) -> Response:
        """Get thread details."""
        try:
            thread = ChatThread.objects.get(id=pk, is_active=True)
        except ChatThread.DoesNotExist:
            return Response(
                {'error': 'Thread not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if not self._can_access(thread, request.user):
            return Response(
                {'error': 'Access denied.'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = ChatThreadSerializer(thread, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_description='Deactivate a chat thread.',
        responses={204: 'Thread deactivated'}
    )
    def delete(self, request: Request, pk: str) -> Response:
        """Deactivate thread (soft delete)."""
        try:
            thread = ChatThread.objects.get(id=pk, is_active=True)
        except ChatThread.DoesNotExist:
            return Response(
                {'error': 'Thread not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if not self._can_access(thread, request.user):
            return Response(
                {'error': 'Access denied.'},
                status=status.HTTP_403_FORBIDDEN
            )

        thread.is_active = False
        thread.save()

        return Response(status=status.HTTP_204_NO_CONTENT)


class ChatMessageListView(APIView):
    """
    GET /api/v1/chat/threads/<id>/messages/
    POST /api/v1/chat/threads/<id>/messages/

    List messages in a thread (paginated, 20 per page) or send a new message.
    Returns: messages array with sender info, content, timestamp, read status.
    Query params: page, limit.
    """
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = StandardPagination

    def _can_access(self, thread: ChatThread, user) -> bool:
        """Check if user is a participant."""
        return thread.participants.filter(id=user.id).exists()

    @swagger_auto_schema(
        operation_description='Get paginated messages in a thread.',
        manual_parameters=[
            openapi.Parameter('page', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=1),
            openapi.Parameter('limit', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=20),
        ],
        responses={200: ChatMessageSerializer(many=True)}
    )
    def get(self, request: Request, pk: str) -> Response:
        """Get messages in a thread (paginated, 20 per page)."""
        try:
            thread = ChatThread.objects.get(id=pk, is_active=True)
        except ChatThread.DoesNotExist:
            return Response(
                {'error': 'Thread not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if not self._can_access(thread, request.user):
            return Response(
                {'error': 'Access denied.'},
                status=status.HTTP_403_FORBIDDEN
            )

        messages = thread.messages.all().select_related('sender')

        paginator = self.pagination_class()
        page = paginator.paginate_queryset(messages, request)

        # Mark unread messages as read (not sent by current user)
        if page:
            unread = [m for m in page if not m.is_read and str(m.sender.id) != str(request.user.id)]
            for msg in unread:
                msg.mark_as_read_by_user(request.user)

        serializer = ChatMessageSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @swagger_auto_schema(
        operation_description='Send a message in a thread.',
        request_body=SendMessageSerializer,
        responses={201: ChatMessageSerializer}
    )
    def post(self, request: Request, pk: str) -> Response:
        """Send a message in a thread."""
        try:
            thread = ChatThread.objects.get(id=pk, is_active=True)
        except ChatThread.DoesNotExist:
            return Response(
                {'error': 'Thread not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if not self._can_access(thread, request.user):
            return Response(
                {'error': 'Access denied.'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = SendMessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        message = ChatMessage.objects.create(
            thread=thread,
            sender=request.user,
            content=serializer.validated_data['content'],
            attachment_url=serializer.validated_data.get('attachment_url', ''),
        )

        # Update thread last message timestamp
        thread.last_message_at = timezone.now()
        thread.save()

        # Emit WebSocket notification
        try:
            from channels.layers import get_channel_layer
            from asgiref.sync import async_to_sync
            channel_layer = get_channel_layer()
            async_to_sync(channel_layer.group_send)(
                f'chat_{pk}',
                {
                    'type': 'chat_message',
                    'message': {
                        'id': str(message.id),
                        'sender_id': str(request.user.id),
                        'sender_name': request.user.full_name,
                        'content': message.content,
                        'created_at': message.created_at.isoformat(),
                        'attachment_url': message.attachment_url,
                        'read': False,
                    }
                }
            )

            # Send unread update to recipient
            recipient = thread.participants.exclude(id=request.user.id).first()
            if recipient:
                from .utils import get_thread_unread_count
                unread_count = get_thread_unread_count(recipient, pk)
                async_to_sync(channel_layer.group_send)(
                    f'user_{recipient.id}',
                    {
                        'type': 'unread_update',
                        'data': {
                            'threadId': str(pk),
                            'totalUnread': unread_count
                        }
                    }
                )
        except Exception as e:
            logger.error(f"Failed to emit WebSocket message: {e}")

        return Response(
            ChatMessageSerializer(message).data,
            status=status.HTTP_201_CREATED
        )


class MarkMessageReadView(APIView):
    """
    PUT /api/v1/chat/messages/<id>/read/

    Mark a single message as read.
    Updates receipt.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Mark a message as read.',
        responses={200: ChatMessageSerializer, 404: 'Not found'}
    )
    def put(self, request: Request, pk: str) -> Response:
        """Mark message as read."""
        try:
            message = ChatMessage.objects.select_related('thread', 'sender').get(id=pk)
        except ChatMessage.DoesNotExist:
            return Response(
                {'error': 'Message not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Only participants can mark messages as read
        if not message.thread.participants.filter(id=request.user.id).exists():
            return Response(
                {'error': 'Access denied.'},
                status=status.HTTP_403_FORBIDDEN
            )

        message.mark_as_read_by_user(request.user)

        return Response(
            ChatMessageSerializer(message).data,
            status=status.HTTP_200_OK
        )


class MarkThreadReadView(APIView):
    """
    POST /api/v1/chat/threads/<id>/read/

    Mark all messages in a thread as read for the current user.
    Returns the count of messages marked as read.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Mark all messages in a thread as read.',
        responses={200: 'Count of messages marked as read'}
    )
    def post(self, request: Request, pk: str) -> Response:
        """Mark all messages in thread as read."""
        try:
            thread = ChatThread.objects.get(id=pk, is_active=True)
        except ChatThread.DoesNotExist:
            return Response(
                {'error': 'Thread not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if not thread.participants.filter(id=request.user.id).exists():
            return Response(
                {'error': 'Access denied.'},
                status=status.HTTP_403_FORBIDDEN
            )

        count = mark_thread_as_read(request.user, pk)

        return Response({
            'success': True,
            'markedCount': count,
            'threadId': str(pk),
        }, status=status.HTTP_200_OK)


class UnreadBadgeView(APIView):
    """
    GET /api/v1/chat/unread-badge/

    Get total unread count across all threads and per-thread breakdown.
    Used by clients for the unread badge indicator.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Get unread badge data (total + per-thread counts).',
        responses={200: 'Unread badge data'}
    )
    def get(self, request: Request) -> Response:
        """Get unread badge data for current user."""
        badge_data = get_unread_badge_data(request.user)
        return Response(badge_data, status=status.HTTP_200_OK)
