"""
Chat utility functions for WorkersCorner.

Unread badge logic, thread helpers, and message status utilities.
"""

import logging
from typing import Dict, List

from django.db.models import Q

from .models import ChatMessage, ChatThread, MessageReceipt

logger = logging.getLogger(__name__)


def get_unread_count(user) -> int:
    """
    Get total unread messages across all threads for a user.

    Args:
        user: User instance to count unread messages for.

    Returns:
        Total count of unread messages in all threads where user is a participant.
    """
    thread_ids = ChatThread.objects.filter(
        participants=user,
        is_active=True
    ).values_list('id', flat=True)

    return ChatMessage.objects.filter(
        thread_id__in=thread_ids,
        is_read=False
    ).exclude(
        sender=user
    ).count()


def get_thread_unread_count(user, thread_id) -> int:
    """
    Get unread count for a specific thread.

    Args:
        user: User instance to count for.
        thread_id: UUID of the chat thread.

    Returns:
        Count of unread messages in the specified thread.
    """
    return ChatMessage.objects.filter(
        thread_id=thread_id,
        is_read=False
    ).exclude(
        sender=user
    ).count()


def get_threads_with_unread(user) -> List[Dict]:
    """
    Get all threads with their unread counts and last message info.

    Args:
        user: User instance to get threads for.

    Returns:
        List of dicts containing threadId, participant info,
        unreadCount, lastMessage, and lastMessageTime.
    """
    threads = ChatThread.objects.filter(
        Q(participants=user),
        is_active=True
    ).select_related('booking').prefetch_related('messages').order_by('-last_message_at')

    result = []
    for thread in threads:
        # Get the other participant
        participants = list(thread.participants.exclude(id=user.id))
        participant = participants[0] if participants else None

        # Count unread messages in this thread
        unread = thread.messages.filter(
            is_read=False
        ).exclude(
            sender=user
        ).count()

        # Get last message
        last_message = thread.messages.order_by('-created_at').first()

        result.append({
            'threadId': str(thread.id),
            'participant': {
                'id': str(participant.id) if participant else None,
                'name': participant.full_name if participant else 'Unknown',
                'email': participant.email if participant else None,
                'role': participant.role if participant else None,
            } if participant else None,
            'bookingId': str(thread.booking.id) if thread.booking else None,
            'subject': thread.subject or '',
            'unreadCount': unread,
            'lastMessage': last_message.content if last_message else None,
            'lastMessageTime': last_message.created_at.isoformat() if last_message else None,
        })

    return result


def mark_thread_as_read(user, thread_id) -> int:
    """
    Mark all messages in a thread as read for a specific user.

    Args:
        user: User marking messages as read.
        thread_id: UUID of the thread to mark.

    Returns:
        Number of messages marked as read.
    """
    unread_messages = ChatMessage.objects.filter(
        thread_id=thread_id,
        is_read=False
    ).exclude(
        sender=user
    )

    count = 0
    for message in unread_messages:
        message.mark_as_read_by_user(user)
        count += 1

    if count > 0:
        logger.debug(f"Marked {count} messages as read in thread {thread_id} for user {user.id}")

    return count


def mark_message_as_read(user, message_id) -> bool:
    """
    Mark a single message as read for a specific user.

    Args:
        user: User marking the message as read.
        message_id: UUID of the message.

    Returns:
        True if message was marked as read, False if already read or not found.
    """
    try:
        message = ChatMessage.objects.get(id=message_id)
    except ChatMessage.DoesNotExist:
        return False

    if message.sender_id == user.id:
        # Don't mark own messages as "unread"
        return False

    if not message.is_read:
        message.mark_as_read_by_user(user)
        return True

    # Already read, but ensure receipt exists
    MessageReceipt.objects.get_or_create(
        message=message,
        user=user,
        defaults={'read_at': __import__('django.utils.timezone', fromlist=['timezone']).now()}
    )
    return True


def create_chat_thread_for_booking(booking, creator) -> ChatThread:
    """
    Create a chat thread linked to a booking with both participants.

    Args:
        booking: Booking instance to link the thread to.
        creator: User who initiated (typically the customer).

    Returns:
        Created ChatThread instance.
    """
    thread = ChatThread.objects.create(
        booking=booking,
        created_by=creator,
        subject=f'Booking: {booking.service.title}',
    )
    thread.participants.add(booking.customer)
    thread.participants.add(booking.worker)

    # Create welcome message
    ChatMessage.objects.create(
        thread=thread,
        sender=creator,
        content=f'Chat started for booking of {booking.service.title}.',
        is_read=True,
    )

    logger.info(f"Chat thread {thread.id} created for booking {booking.id}")
    return thread


def get_unread_badge_data(user) -> Dict:
    """
    Get all data needed for the unread badge indicator.

    Args:
        user: User to get badge data for.

    Returns:
        Dict with total unread count and per-thread breakdown.
    """
    threads_data = get_threads_with_unread(user)
    total_unread = sum(t['unreadCount'] for t in threads_data)

    return {
        'totalUnread': total_unread,
        'threads': [
            {
                'threadId': t['threadId'],
                'unreadCount': t['unreadCount'],
            }
            for t in threads_data
        ]
    }
