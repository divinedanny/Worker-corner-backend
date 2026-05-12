"""
Cancellation Fee Logic for WorkersCorner.

Implements the business rules for calculating cancellation fees:
- 50% fee if customer cancels within 60 minutes of worker starting (ON_THE_MOVE)
- No fee if worker cancels
- No fee if cancelled before ON_THE_MOVE status
- Fee is added to customer's outstanding_balance
"""

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from .models import BookingStatus


def calculate_cancellation_fee(booking, cancelled_by) -> Decimal:
    """
    Calculate cancellation fee based on PRD rules:

    - Fee applies if customer cancels < 60 minutes after worker status
      became ON_THE_MOVE
    - AND worker status is ON_THE_MOVE or later
    - Fee is 50% of total amount
    - Only applies when customer cancels (not worker)

    Args:
        booking: The Booking instance being cancelled
        cancelled_by: The User who is cancelling

    Returns:
        Decimal: The cancellation fee amount (0 if no fee applies)
    """
    # No fee if worker or admin cancels
    if str(booking.worker.id) == str(cancelled_by.id):
        return Decimal('0.00')

    # No fee if customer cancels but booking is before ON_THE_MOVE
    if booking.status not in (BookingStatus.ON_THE_MOVE, BookingStatus.ARRIVED):
        return Decimal('0.00')

    # Check if booking was ON_THE_MOVE and we have a timestamp
    if not booking.started_at:
        return Decimal('0.00')

    time_since_on_the_move = timezone.now() - booking.started_at
    time_window_minutes = getattr(settings, 'WC_CANCELLATION_TIME_WINDOW_MINUTES', 60)

    # If cancelled within the time window of worker starting
    if time_since_on_the_move < timedelta(minutes=time_window_minutes):
        fee_percentage = getattr(settings, 'WC_CANCELLATION_FEE_PERCENTAGE', 50)
        fee = booking.total_amount * Decimal(fee_percentage) / Decimal(100)
        return fee.quantize(Decimal('0.01'))

    return Decimal('0.00')


def is_cancellation_window_active(booking) -> bool:
    """
    Check if we're within the cancellation fee window.

    Returns True if:
    - Booking status is ON_THE_MOVE
    - AND less than 60 minutes have passed since started_at
    """
    time_window = timedelta(
        minutes=getattr(settings, 'WC_CANCELLATION_TIME_WINDOW_MINUTES', 60)
    )

    if booking.status != BookingStatus.ON_THE_MOVE or not booking.started_at:
        return False

    time_since = timezone.now() - booking.started_at
    return time_since < time_window


def get_remaining_cancellation_window_minutes(booking) -> int:
    """
    Get remaining minutes in the cancellation fee window.

    Returns 0 if the window is not active or has expired.
    """
    if not is_cancellation_window_active(booking):
        return 0

    time_window = timedelta(
        minutes=getattr(settings, 'WC_CANCELLATION_TIME_WINDOW_MINUTES', 60)
    )
    time_since = timezone.now() - booking.started_at
    remaining = time_window - time_since

    return max(0, int(remaining.total_seconds() // 60))


def get_cancellation_summary(booking, cancelled_by) -> dict:
    """
    Get a full summary of what will happen if the booking is cancelled.

    Returns:
        dict with fee_amount, refund_amount, adds_to_balance, reason
    """
    fee = calculate_cancellation_fee(booking, cancelled_by)
    is_worker = str(booking.worker.id) == str(cancelled_by.id)

    if fee > 0:
        refund_amount = booking.total_amount - fee
        adds_to_balance = fee
    else:
        refund_amount = booking.total_amount
        adds_to_balance = Decimal('0.00')

    return {
        'fee_amount': fee,
        'refund_amount': refund_amount,
        'adds_to_balance': adds_to_balance,
        'is_worker_cancel': is_worker,
        'is_fee_applicable': fee > 0,
        'time_window_minutes': getattr(settings, 'WC_CANCELLATION_TIME_WINDOW_MINUTES', 60),
        'fee_percentage': getattr(settings, 'WC_CANCELLATION_FEE_PERCENTAGE', 50),
    }
