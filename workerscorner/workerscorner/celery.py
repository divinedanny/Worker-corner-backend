"""
Celery configuration for WorkersCorner.

Defines the Celery application instance and beat schedule
for all periodic tasks across the platform.

To run:
    celery -A workerscorner worker -l info
    celery -A workerscorner beat -l info
"""

import logging
import os

from celery import Celery
from celery.signals import beat_init, worker_ready

logger = logging.getLogger(__name__)

# Set default Django settings module
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'workerscorner.settings')

app = Celery('workerscorner')

# Load config from Django settings
app.config_from_object('django.conf:settings', namespace='CELERY')

# ── Beat Schedule ──────────────────────────────────────────────────────
# All intervals in seconds. Use celery.schedules.crontab for cron-like scheduling.

app.conf.beat_schedule = {
    # ── Bookings (every minute) ────────────────────────────────────────
    'process-cancellation-fees': {
        'task': 'apps.bookings.cron.process_cancellation_fees',
        'schedule': 60.0,  # Every 60 seconds
        'options': {'queue': 'default'},
    },

    # ── Bookings (every hour) ──────────────────────────────────────────
    'auto-cancel-pending-bookings': {
        'task': 'apps.bookings.cron.auto_cancel_pending_bookings',
        'schedule': 3600.0,  # Every hour
        'options': {'queue': 'default'},
    },

    # ── Bookings (daily) ───────────────────────────────────────────────
    'escrow-aging-alert': {
        'task': 'apps.bookings.cron.escrow_aging_alert',
        'schedule': 86400.0,  # Daily
        'options': {'queue': 'default'},
    },

    # ── Chat (daily) ───────────────────────────────────────────────────
    'cleanup-old-read-receipts': {
        'task': 'apps.chat.cron.cleanup_old_read_receipts',
        'schedule': 86400.0,  # Daily
        'options': {'queue': 'default'},
    },

    # ── Users (daily at 9 AM) ──────────────────────────────────────────
    'send-meeting-reminders': {
        'task': 'apps.users.cron.send_meeting_reminders',
        'schedule': 'crontab(hour=9, minute=0)',  # Daily at 9:00 AM
        'options': {'queue': 'default'},
    },

    # ── Users (daily) ──────────────────────────────────────────────────
    'cleanup-pending-provider-meetings': {
        'task': 'apps.users.cron.cleanup_old_meetings',
        'schedule': 86400.0,  # Daily
        'options': {'queue': 'default'},
    },

    # ── Payments (every 30 minutes) ────────────────────────────────────
    'process-pending-payouts': {
        'task': 'apps.payments.tasks.process_pending_payouts',
        'schedule': 1800.0,  # Every 30 minutes
        'options': {'queue': 'payments'},
    },

    # ── Users (weekly) ─────────────────────────────────────────────────
    'send-provider-meeting-notifications': {
        'task': 'apps.users.tasks.send_provider_meeting_notifications',
        'schedule': 604800.0,  # Every 7 days
        'options': {'queue': 'default'},
    },
}

# ── Celery Settings ────────────────────────────────────────────────────
app.conf.update(
    # Task execution
    task_always_eager=False,  # Never run tasks synchronously in production
    task_store_eager_result=False,

    # Acknowledge tasks only after completion (at-least-once semantics)
    task_acks_late=True,
    task_reject_on_worker_lost=True,

    # Result backend expiry (7 days)
    result_expires=604800,

    # Worker settings
    worker_prefetch_multiplier=1,  # Fair task distribution
    worker_max_tasks_per_child=1000,  # Restart worker after N tasks (memory leak prevention)

    # Task time limits (30 minutes hard limit, 15 minutes soft)
    task_time_limit=1800,
    task_soft_time_limit=900,

    # Beat scheduler
    beat_scheduler='celery.beat.PersistentScheduler',
    beat_schedule_filename='/var/lib/celery/beat-schedule.db',
    beat_sync_every=1,
)

# Auto-discover tasks from all installed apps
app.autodiscover_tasks()


# ── Signals ────────────────────────────────────────────────────────────

@beat_init.connect
def on_beat_init(sender, **kwargs):
    """Log when beat scheduler starts."""
    logger.info("Celery beat scheduler initialized")


@worker_ready.connect
def on_worker_ready(sender, **kwargs):
    """Log when a worker is fully ready."""
    logger.info(f"Celery worker ready: {sender}")
