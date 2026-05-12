"""
Chat models for WorkersCorner.

Supports conversation threads between users with message history,
read receipts, and typing indicators.
"""

import uuid

from django.db import models
from django.utils.translation import gettext_lazy as _


class ChatThread(models.Model):
    """
    A conversation thread between two or more users.

    Typically links a customer and a worker (provider/individual).
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    booking = models.OneToOneField(
        'bookings.Booking',
        on_delete=models.CASCADE,
        related_name='chat_thread',
        blank=True,
        null=True,
        help_text=_('Optional booking linked to this conversation.')
    )
    participants = models.ManyToManyField(
        'users.User',
        related_name='chat_threads',
        help_text=_('Users in this conversation.')
    )
    created_by = models.ForeignKey(
        'users.User',
        on_delete=models.PROTECT,
        related_name='created_threads',
        help_text=_('User who initiated the conversation.')
    )
    subject = models.CharField(
        max_length=255,
        blank=True,
        help_text=_('Optional subject/topic for the conversation.')
    )
    is_active = models.BooleanField(
        default=True,
        db_index=True,
    )
    last_message_at = models.DateTimeField(
        blank=True,
        null=True,
        db_index=True,
        help_text=_('Timestamp of the last message in the thread.')
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'chat_threads'
        ordering = ['-last_message_at', '-created_at']
        verbose_name = _('chat thread')
        verbose_name_plural = _('chat threads')

    def __str__(self) -> str:
        return f'Thread {self.id} ({self.subject or "No subject"})'

    @property
    def unread_count_for(self, user) -> int:
        """Count unread messages for a specific user."""
        return self.messages.filter(
            is_read=False
        ).exclude(
            sender=user
        ).count()


class ChatMessage(models.Model):
    """
    Individual message within a chat thread.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    thread = models.ForeignKey(
        ChatThread,
        on_delete=models.CASCADE,
        related_name='messages',
        help_text=_('The conversation thread this message belongs to.')
    )
    sender = models.ForeignKey(
        'users.User',
        on_delete=models.PROTECT,
        related_name='sent_messages',
        help_text=_('User who sent the message.')
    )
    content = models.TextField(
        help_text=_('Message content.')
    )
    is_read = models.BooleanField(
        default=False,
        db_index=True,
        help_text=_('Whether the message has been read by all participants.')
    )
    read_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text=_('When the message was first read.')
    )
    attachment_url = models.URLField(
        blank=True,
        null=True,
        help_text=_('Optional file attachment URL.')
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'chat_messages'
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['thread', 'created_at']),
            models.Index(fields=['thread', 'is_read']),
            models.Index(fields=['sender', 'created_at']),
        ]
        verbose_name = _('chat message')
        verbose_name_plural = _('chat messages')

    def __str__(self) -> str:
        return f'Message from {self.sender.email} at {self.created_at}'

    def mark_as_read(self) -> None:
        """Mark message as read."""
        if not self.is_read:
            from django.utils import timezone
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=['is_read', 'read_at'])

    def mark_as_read_by_user(self, user) -> None:
        """Mark message as read by a specific user, creating a receipt."""
        self.mark_as_read()
        MessageReceipt.objects.get_or_create(
            message=self,
            user=user,
            defaults={'read_at': timezone.now()}
        )


class MessageReceipt(models.Model):
    """
    Track read receipts per user per message.

    Enables precise read status tracking when multiple participants
    view a message at different times.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    message = models.ForeignKey(
        ChatMessage,
        on_delete=models.CASCADE,
        related_name='receipts',
        help_text=_('The message this receipt is for.')
    )
    user = models.ForeignKey(
        'users.User',
        on_delete=models.CASCADE,
        help_text=_('User who read the message.')
    )
    read_at = models.DateTimeField(
        auto_now_add=True,
        help_text=_('When the user read the message.')
    )

    class Meta:
        db_table = 'message_receipts'
        unique_together = [('message', 'user')]
        verbose_name = _('message receipt')
        verbose_name_plural = _('message receipts')

    def __str__(self) -> str:
        return f'Receipt: {self.user.email} read message {self.message.id}'
