"""
Serializers for the Chat app.

Handles thread and message serialization for REST API endpoints.
"""

from rest_framework import serializers

from apps.users.serializers import UserSerializer

from .models import ChatMessage, ChatThread


class ChatMessageSerializer(serializers.ModelSerializer):
    """Serializer for chat messages."""

    sender_name = serializers.CharField(source='sender.full_name', read_only=True)
    sender_role = serializers.CharField(source='sender.role', read_only=True)

    class Meta:
        model = ChatMessage
        fields = [
            'id', 'thread', 'sender', 'sender_name', 'sender_role',
            'content', 'is_read', 'read_at', 'attachment_url',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'sender', 'sender_name', 'sender_role',
            'is_read', 'read_at', 'created_at', 'updated_at',
        ]


class ChatThreadSerializer(serializers.ModelSerializer):
    """Serializer for chat threads."""

    participants_details = UserSerializer(source='participants', many=True, read_only=True)
    last_message = serializers.SerializerMethodField()
    unread_count = serializers.SerializerMethodField()

    class Meta:
        model = ChatThread
        fields = [
            'id', 'booking', 'participants', 'participants_details',
            'created_by', 'subject', 'is_active',
            'last_message', 'last_message_at', 'unread_count',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'created_by', 'last_message_at',
            'created_at', 'updated_at',
        ]

    def get_last_message(self, obj: ChatThread) -> dict:
        """Return the last message in the thread."""
        last = obj.messages.order_by('-created_at').first()
        if last:
            return {
                'id': str(last.id),
                'content': last.content,
                'sender_name': last.sender.full_name,
                'created_at': last.created_at.isoformat(),
                'is_read': last.is_read,
            }
        return None

    def get_unread_count(self, obj: ChatThread) -> int:
        """Return unread count for current user."""
        request = self.context.get('request')
        if request and hasattr(request, 'user'):
            return obj.unread_count_for(request.user)
        return 0


class CreateThreadSerializer(serializers.ModelSerializer):
    """Serializer for creating a chat thread."""

    participant_ids = serializers.ListField(
        child=serializers.UUIDField(),
        write_only=True,
        help_text='IDs of participants (excluding creator)'
    )
    initial_message = serializers.CharField(
        required=False,
        allow_blank=True,
        write_only=True,
    )

    class Meta:
        model = ChatThread
        fields = ['booking', 'subject', 'participant_ids', 'initial_message']

    def create(self, validated_data: dict) -> ChatThread:
        """Create thread with participants and optional initial message."""
        from apps.users.models import User

        participant_ids = validated_data.pop('participant_ids', [])
        initial_message = validated_data.pop('initial_message', '')
        creator = self.context['request'].user

        thread = ChatThread.objects.create(
            created_by=creator,
            **validated_data
        )

        # Add creator and participants
        thread.participants.add(creator)
        for uid in participant_ids:
            try:
                user = User.objects.get(id=uid)
                thread.participants.add(user)
            except User.DoesNotExist:
                pass

        # Create initial message if provided
        if initial_message:
            ChatMessage.objects.create(
                thread=thread,
                sender=creator,
                content=initial_message,
            )
            from django.utils import timezone
            thread.last_message_at = timezone.now()
            thread.save()

        return thread


class SendMessageSerializer(serializers.ModelSerializer):
    """Serializer for sending a message in a thread."""

    class Meta:
        model = ChatMessage
        fields = ['content', 'attachment_url']
