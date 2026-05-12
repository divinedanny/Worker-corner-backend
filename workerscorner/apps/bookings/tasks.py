"""
Celery tasks for the Bookings app.

Handles background jobs like cancellation fee processing.
"""

import logging

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .models import Booking, BookingStatus

logger = logging.getLogger(__name__)


@shared_task
def process_cancellation_fees():
    """
    Periodic task to process any pending cancellation fees.

    Runs every minute to ensure timely application of fees.
    Currently, fees are applied synchronously during cancellation,
    but this task can be used for additional processing.
    """
    from decimal import Decimal

    # Find cancelled bookings with fees that haven't been processed
    pending_fees = Booking.objects.filter(
        status=BookingStatus.CANCELLED,
        cancellation_fee__gt=Decimal('0.00'),
    )

    count = 0
    for booking in pending_fees:
        # Ensure fee is reflected in user's outstanding balance
        customer = booking.customer
        if customer.outstanding_balance < booking.cancellation_fee:
            customer.outstanding_balance = booking.cancellation_fee
            customer.save()
            count += 1

    if count > 0:
        logger.info(f"Processed cancellation fees for {count} bookings")

    return f"Processed {count} cancellation fees"


@shared_task
def auto_cancel_unaccepted_bookings():
    """
    Auto-cancel bookings that have been pending acceptance too long.
    """
    from datetime import timedelta

    expiry_time = timezone.now() - timedelta(hours=48)
    expired = Booking.objects.filter(
        status=BookingStatus.PENDING_ACCEPTANCE,
        created_at__lt=expiry_time,
    )

    count = expired.count()
    for booking in expired:
        booking.status = BookingStatus.CANCELLED
        booking.cancellation_reason = 'Auto-cancelled: no response within 48 hours'
        booking.cancelled_at = timezone.now()
        booking.save()

    if count > 0:
        logger.info(f"Auto-cancelled {count} expired bookings")

    return f"Auto-cancelled {count} bookings"
