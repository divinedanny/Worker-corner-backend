"""
Chat Cleanup Cron Jobs for WorkersCorner.

Celery beat scheduled tasks for maintenance of chat data:
1. Clean up old read receipts older than 90 days

All tasks are idempotent and use database transactions for safety.
"""

import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from .models import MessageReceipt

logger = logging.getLogger(__name__)


@shared_task
def cleanup_old_read_receipts():
    """
    Run daily. Clean up read receipts older than 90 days.

    Idempotent: Deleting old records is safe to run multiple times.
    Each run only affects records older than the cutoff.
    """
    cutoff = timezone.now() - timedelta(days=90)
    deleted, _ = MessageReceipt.objects.filter(read_at__lt=cutoff).delete()

    if deleted > 0:
        logger.info(f"Deleted {deleted} old read receipts (older than 90 days)")

    return f"Deleted {deleted} old read receipts"
