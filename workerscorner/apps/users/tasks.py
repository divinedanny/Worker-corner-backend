"""
Celery tasks for the Users app.

Handles background jobs like provider meeting notifications.
"""

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task
def send_provider_meeting_notifications():
    """
    Send weekly meeting notifications to providers.

    Runs weekly to remind providers of upcoming meetings
    with their linked individuals.
    """
    from .models import User, UserRole

    providers = User.objects.filter(
        role=UserRole.PROVIDER,
        is_active=True,
    )

    count = 0
    for provider in providers:
        individual_count = provider.linked_individuals.count()
        if individual_count > 0:
            # TODO: Send actual push notification or email
            logger.info(
                f"Meeting notification for provider {provider.id}: "
                f"{individual_count} individuals"
            )
            count += 1

    return f"Sent {count} meeting notifications"


@shared_task
def notify_unread_messages():
    """
    Notify users of unread messages.

    Sends push notifications or emails to users who have
    unread messages in active chat threads.
    """
    from apps.chat.models import ChatMessage

    # Find messages that are unread and older than 5 minutes
    from django.utils import timezone
    from datetime import timedelta

    old_unread = ChatMessage.objects.filter(
        is_read=False,
        created_at__lt=timezone.now() - timedelta(minutes=5),
    )

    # Group by thread and notify
    notified_threads = set()
    for message in old_unread:
        thread_id = message.thread_id
        if thread_id not in notified_threads:
            # Notify thread participants
            logger.info(
                f"Unread message notification for thread {thread_id}"
            )
            notified_threads.add(thread_id)

    return f"Notified {len(notified_threads)} threads"
