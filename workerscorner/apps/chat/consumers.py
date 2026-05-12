"""
WebSocket consumers for the Chat app.

Enhanced ChatConsumer with JWT authentication, real-time messaging,
unread count updates, typing indicators, and push notification triggers.
"""

import json
import logging
from urllib.parse import parse_qs

from channels.generic.websocket import AsyncJsonWebsocketConsumer
from channels.db import database_sync_to_async
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)


class ChatConsumer(AsyncJsonWebsocketConsumer):
    """
    WebSocket consumer for real-time chat.

    Features:
    - One room group per booking chat thread (chat_<thread_id>)
    - JWT authentication via query string token parameter
    - Message sending with database persistence
    - Read receipt tracking
    - Typing indicators
    - Unread count broadcasts via user-specific channels
    - Push notification triggers on new messages
    """

    async def connect(self):
        """
        Authenticate via JWT from query string and join thread group.
        """
        self.thread_id = self.scope['url_route']['kwargs']['thread_id']
        self.room_group_name = f'chat_{self.thread_id}'
        self.user = None
        self.user_channel = None

        # Authenticate via JWT from query string
        try:
            query_string = self.scope['query_string'].decode('utf-8')
            query_params = parse_qs(query_string)
            token = query_params.get('token', [None])[0]
        except Exception:
            token = None

        if not token:
            logger.warning("WebSocket connect rejected: no token provided")
            await self.close(code=4001)
            return

        user = await self.authenticate_token(token)

        if not user:
            logger.warning("WebSocket connect rejected: invalid JWT token")
            await self.close(code=4001)
            return

        self.user = user
        self.user_channel = f'user_{user["id"]}'

        # Verify user is part of this thread
        is_participant = await self.is_thread_participant(user['id'], self.thread_id)
        if not is_participant:
            logger.warning(
                f"User {user['id']} tried to join thread {self.thread_id} "
                "but is not a participant"
            )
            await self.close(code=4003)
            return

        # Join room group and user-specific channel
        await self.channel_layer.group_add(self.room_group_name, self.channel_name)
        await self.channel_layer.group_add(self.user_channel, self.channel_name)
        await self.accept()

        # Mark messages as read when user opens thread
        await self.mark_thread_read(user['id'], self.thread_id)

        logger.info(
            f"User {user['id']} ({user['email']}) connected to thread {self.thread_id}"
        )

        # Send confirmation
        await self.send_json({
            'type': 'connected',
            'data': {
                'threadId': str(self.thread_id),
                'userId': str(user['id']),
            }
        })

    async def disconnect(self, close_code):
        """Leave thread group and user-specific channel."""
        try:
            if self.room_group_name:
                await self.channel_layer.group_discard(
                    self.room_group_name, self.channel_name
                )
            if self.user_channel:
                await self.channel_layer.group_discard(
                    self.user_channel, self.channel_name
                )
        except Exception as e:
            logger.error(f"Error in disconnect: {e}")

        user_id = getattr(self.user, 'get', lambda k: 'unknown')('id') if self.user else 'unknown'
        logger.info(f"User {user_id} disconnected from thread {getattr(self, 'thread_id', 'unknown')} (code={close_code})")

    async def receive_json(self, content):
        """
        Handle incoming JSON actions.

        Actions:
        - sendMessage: Save and broadcast a new message
        - markAsRead: Mark specific message(s) as read
        - typing: Broadcast typing indicator
        """
        action = content.get('action')
        data = content.get('data', {})

        if action == 'sendMessage':
            await self.handle_send_message(data)
        elif action == 'markAsRead':
            await self.handle_mark_read(data)
        elif action == 'typing':
            await self.handle_typing(data)
        else:
            await self.send_json({
                'type': 'error',
                'data': {'message': f'Unknown action: {action}'}
            })

    # ── Action Handlers ─────────────────────────────────────────────────

    async def handle_send_message(self, data):
        """
        Save message to database, broadcast to room, send unread update,
        and trigger push notification to recipient.
        """
        content_text = data.get('content', '').strip()
        if not content_text:
            await self.send_json({
                'type': 'error',
                'data': {'message': 'Message content cannot be empty'}
            })
            return

        # Save message to database
        message = await self.create_message(
            thread_id=self.thread_id,
            sender_id=self.user['id'],
            content=content_text,
            attachment_url=data.get('attachmentUrl', '')
        )

        if not message:
            await self.send_json({
                'type': 'error',
                'data': {'message': 'Failed to save message'}
            })
            return

        # Broadcast message to room
        await self.channel_layer.group_send(
            self.room_group_name,
            {
                'type': 'chat_message',
                'message': {
                    'messageId': str(message['id']),
                    'threadId': str(self.thread_id),
                    'senderId': str(message['sender_id']),
                    'senderName': message['sender_name'],
                    'content': message['content'],
                    'timestamp': message['created_at'],
                    'attachmentUrl': message.get('attachment_url', ''),
                    'read': False
                }
            }
        )

        # Update unread count for recipient
        recipient = await self.get_recipient(self.thread_id, self.user['id'])
        if recipient:
            unread_count = await self.get_unread_count_for_user(
                recipient['id'], self.thread_id
            )

            # Send unread update to recipient's user channel
            await self.channel_layer.group_send(
                f"user_{recipient['id']}",
                {
                    'type': 'unread_update',
                    'data': {
                        'threadId': str(self.thread_id),
                        'totalUnread': unread_count
                    }
                }
            )

            # Send push notification to recipient
            await self.send_push_notification(recipient, {
                'title': f'New message from {self.user["first_name"]}',
                'body': content_text[:100],
                'data': {
                    'type': 'CHAT_MESSAGE',
                    'threadId': str(self.thread_id),
                    'senderId': str(self.user['id']),
                }
            })

    async def handle_mark_read(self, data):
        """Mark message(s) as read."""
        message_id = data.get('messageId')
        mark_all = data.get('markAll', False)

        if mark_all:
            # Mark all messages in thread as read
            count = await self.mark_thread_read(self.user['id'], self.thread_id)
            await self.send_json({
                'type': 'allMarkedRead',
                'data': {
                    'threadId': str(self.thread_id),
                    'markedCount': count
                }
            })
        elif message_id:
            # Mark single message as read
            success = await self.mark_message_read(self.user['id'], message_id)
            await self.send_json({
                'type': 'messageMarkedRead',
                'data': {
                    'messageId': str(message_id),
                    'success': success
                }
            })
        else:
            await self.send_json({
                'type': 'error',
                'data': {'message': 'messageId or markAll required'}
            })

    async def handle_typing(self, data):
        """Broadcast typing indicator to room."""
        is_typing = data.get('isTyping', True)

        await self.channel_layer.group_send(
            self.room_group_name,
            {
                'type': 'typing_indicator',
                'data': {
                    'userId': str(self.user['id']),
                    'userName': self.user['full_name'],
                    'isTyping': is_typing,
                    'threadId': str(self.thread_id)
                }
            }
        )

    # ── Event Handlers (called by channel_layer) ────────────────────────

    async def chat_message(self, event):
        """Forward chat message to WebSocket client."""
        await self.send_json({
            'type': 'newMessage',
            'message': event['message']
        })

    async def unread_update(self, event):
        """Forward unread count update to WebSocket client."""
        await self.send_json({
            'type': 'unreadCountUpdate',
            'data': event['data']
        })

    async def typing_indicator(self, event):
        """Forward typing indicator to WebSocket client."""
        await self.send_json({
            'type': 'typing',
            'data': event['data']
        })

    # ── Database Helpers ────────────────────────────────────────────────

    @database_sync_to_async
    def authenticate_token(self, token: str) -> dict:
        """
        Authenticate JWT token and return user dict.

        Returns user dict with id, email, first_name, last_name, full_name
        or None if token is invalid.
        """
        try:
            import jwt
            from jwt.exceptions import InvalidTokenError

            # Decode JWT without verification of signature first to check format
            payload = jwt.decode(
                token,
                settings.SECRET_KEY,
                algorithms=['HS256'],
                options={'verify_exp': True}
            )

            user_id = payload.get('sub') or payload.get('user_id')
            if not user_id:
                return None

            # Validate user exists and is active
            from apps.users.models import User
            try:
                user = User.objects.get(id=user_id, is_active=True)
                return {
                    'id': str(user.id),
                    'email': user.email,
                    'first_name': user.first_name,
                    'last_name': user.last_name,
                    'full_name': user.full_name,
                }
            except User.DoesNotExist:
                return None

        except InvalidTokenError:
            return None
        except Exception as e:
            logger.error(f"JWT authentication error: {e}")
            return None

    @database_sync_to_async
    def is_thread_participant(self, user_id: str, thread_id: str) -> bool:
        """Check if user is a participant in the thread."""
        try:
            from .models import ChatThread
            thread = ChatThread.objects.get(id=thread_id, is_active=True)
            return thread.participants.filter(id=user_id).exists()
        except ChatThread.DoesNotExist:
            return False

    @database_sync_to_async
    def create_message(self, thread_id: str, sender_id: str, content: str,
                       attachment_url: str = '') -> dict:
        """Save message to database and return serialized data."""
        try:
            from .models import ChatMessage, ChatThread

            thread = ChatThread.objects.get(id=thread_id)

            message = ChatMessage.objects.create(
                thread=thread,
                sender_id=sender_id,
                content=content,
                attachment_url=attachment_url or None,
            )

            # Update thread last message timestamp
            thread.last_message_at = timezone.now()
            thread.save(update_fields=['last_message_at'])

            return {
                'id': str(message.id),
                'sender_id': str(sender_id),
                'sender_name': message.sender.full_name,
                'content': message.content,
                'created_at': message.created_at.isoformat(),
                'attachment_url': message.attachment_url or '',
            }
        except Exception as e:
            logger.error(f"Failed to create message: {e}")
            return None

    @database_sync_to_async
    def get_recipient(self, thread_id: str, sender_id: str) -> dict:
        """Get the other participant in the thread (the recipient)."""
        try:
            from apps.users.models import User
            from .models import ChatThread

            thread = ChatThread.objects.get(id=thread_id)
            recipient = thread.participants.exclude(id=sender_id).first()

            if recipient:
                return {
                    'id': str(recipient.id),
                    'email': recipient.email,
                    'first_name': recipient.first_name,
                    'last_name': recipient.last_name,
                    'full_name': recipient.full_name,
                }
            return None
        except Exception as e:
            logger.error(f"Failed to get recipient: {e}")
            return None

    @database_sync_to_async
    def get_unread_count_for_user(self, user_id: str, thread_id: str) -> int:
        """Get unread message count for a specific user in a thread."""
        try:
            from .models import ChatMessage
            return ChatMessage.objects.filter(
                thread_id=thread_id,
                is_read=False
            ).exclude(
                sender_id=user_id
            ).count()
        except Exception:
            return 0

    @database_sync_to_async
    def mark_thread_read(self, user_id: str, thread_id: str) -> int:
        """Mark all messages in a thread as read for a user."""
        try:
            from django.utils import timezone
            from .models import ChatMessage, MessageReceipt

            unread_messages = ChatMessage.objects.filter(
                thread_id=thread_id,
                is_read=False
            ).exclude(sender_id=user_id)

            count = 0
            for message in unread_messages:
                message.is_read = True
                message.read_at = timezone.now()
                message.save(update_fields=['is_read', 'read_at'])
                MessageReceipt.objects.get_or_create(
                    message=message,
                    user_id=user_id,
                    defaults={'read_at': timezone.now()}
                )
                count += 1

            return count
        except Exception as e:
            logger.error(f"Failed to mark thread as read: {e}")
            return 0

    @database_sync_to_async
    def mark_message_read(self, user_id: str, message_id: str) -> bool:
        """Mark a single message as read for a user."""
        try:
            from django.utils import timezone
            from .models import ChatMessage, MessageReceipt

            message = ChatMessage.objects.get(id=message_id)

            if str(message.sender_id) == str(user_id):
                return False

            if not message.is_read:
                message.is_read = True
                message.read_at = timezone.now()
                message.save(update_fields=['is_read', 'read_at'])

            MessageReceipt.objects.get_or_create(
                message=message,
                user_id=user_id,
                defaults={'read_at': timezone.now()}
            )
            return True
        except ChatMessage.DoesNotExist:
            return False
        except Exception as e:
            logger.error(f"Failed to mark message as read: {e}")
            return False

    @database_sync_to_async
    def send_push_notification(self, recipient: dict, notification_data: dict):
        """
        Trigger push notification to recipient.

        This runs in a sync context but delegates to the async notification
        service via a thread pool.
        """
        try:
            from apps.users.notifications import PushNotificationService

            service = PushNotificationService()
            title = notification_data.get('title', 'WorkersCorner')
            body = notification_data.get('body', '')
            data = notification_data.get('data', {})

            # Convert data values to strings (FCM requirement)
            str_data = {k: str(v) for k, v in data.items()}

            from apps.users.models import User
            try:
                user = User.objects.get(id=recipient['id'])
                service.send_to_user(user, title, body, str_data)
            except User.DoesNotExist:
                pass

        except Exception as e:
            logger.error(f"Failed to send push notification: {e}")
