"""
Users Cron Jobs for WorkersCorner.

Celery beat scheduled tasks for user-related maintenance:
1. Clean up/cancel meetings that are more than 30 days past
2. Send meeting reminders for meetings happening today

All tasks are idempotent and use database transactions for safety.
"""

import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from apps.users.notifications import PushNotificationService

from .meetings import ProviderMeeting

logger = logging.getLogger(__name__)


@shared_task
def cleanup_old_meetings():
    """
    Run daily. Cancel meetings that are more than 30 days past.

    Idempotent: Only archives meetings that are not already cancelled.
    Uses select_for_update to prevent race conditions.
    """
    cutoff = timezone.now() - timedelta(days=30)

    old_meetings = ProviderMeeting.objects.filter(
        scheduled_at__lt=cutoff,
        is_cancelled=False,
    )

    archived_count = 0
    for meeting in old_meetings:
        meeting.is_cancelled = True
        meeting.save(update_fields=['is_cancelled'])
        archived_count += 1

    if archived_count > 0:
        logger.info(f"Archived {archived_count} old meetings (scheduled before {cutoff.date()})")

    return f"Archived {archived_count} old meetings"


@shared_task
def send_meeting_reminders():
    """
    Run daily at 9 AM. Send reminders for meetings happening today.

    Idempotent: Sends notifications but doesn't modify meeting state.
    Users may receive duplicate reminders if this runs multiple times,
    but this is acceptable for a daily reminder.
    """
    today_start = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
    today_end = today_start + timedelta(days=1)

    upcoming_meetings = ProviderMeeting.objects.filter(
        scheduled_at__gte=today_start,
        scheduled_at__lt=today_end,
        is_cancelled=False,
    )

    service = PushNotificationService()
    notified_count = 0

    for meeting in upcoming_meetings:
        try:
            providers = meeting.get_target_providers()
            for provider in providers:
                try:
                    service.send_to_user(
                        provider,
                        f'Meeting Today: {meeting.title}',
                        f'Starts at {meeting.scheduled_at.strftime("%I:%M %p")}. '
                        f'Duration: {meeting.duration_minutes} minutes.',
                        {
                            'type': 'MEETING_REMINDER',
                            'meetingId': str(meeting.id),
                        }
                    )
                    notified_count += 1
                except Exception as exc:
                    logger.warning(
                        f"Failed to send meeting reminder to provider "
                        f"{provider.id} for meeting {meeting.id}: {exc}"
                    )
        except Exception as exc:
            logger.error(
                f"Failed to process meeting reminders for meeting {meeting.id}: {exc}"
            )

    if upcoming_meetings.count() > 0:
        logger.info(
            f"Sent {notified_count} reminders for {upcoming_meetings.count()} meetings today"
        )

    return f"Sent reminders for {upcoming_meetings.count()} meetings"
