"""
Push Notification Service for WorkersCorner.

Firebase Cloud Messaging integration for sending push notifications
to users across Android and iOS platforms.

Includes booking lifecycle notification helpers and WebSocket-triggered
chat notification dispatch.
"""

import logging
import os
from typing import Any, Dict, List, Optional

from django.conf import settings

logger = logging.getLogger(__name__)

# Lazy import for firebase_admin to avoid import errors when not configured
_firebase_initialized = False


def _get_messaging():
    """Lazy import and initialization of Firebase messaging."""
    global _firebase_initialized
    try:
        import firebase_admin
        from firebase_admin import messaging, credentials

        if not _firebase_initialized:
            fcm_path = getattr(settings, 'FCM_SERVICE_ACCOUNT_PATH', None)
            if fcm_path and os.path.exists(str(fcm_path)):
                cred = credentials.Certificate(str(fcm_path))
                firebase_admin.initialize_app(cred)
                _firebase_initialized = True
            else:
                # Mock mode for development/testing
                logger.warning(
                    "FCM_SERVICE_ACCOUNT_PATH not configured. "
                    "Push notifications will be logged but not sent."
                )
                return None
        return messaging
    except ImportError:
        logger.warning("firebase_admin not installed. Push notifications disabled.")
        return None


class PushNotificationService:
    """
    Send push notifications via Firebase Cloud Messaging.

    Handles individual user notifications, topic-based broadcasts,
    and multicast sends. Automatically invalidates stale FCM tokens.
    """

    def __init__(self):
        self.messaging = _get_messaging()
        self._mock_mode = self.messaging is None

    def _log_mock(self, title: str, body: str, data: Dict[str, str], token: str = None, topic: str = None):
        """Log notification in mock mode (no Firebase configured)."""
        target = f"token={token[:20]}..." if token else f"topic={topic}"
        logger.info(f"[MOCK PUSH] {target} | {title}: {body} | data={data}")
        return True

    def send_to_user(self, user, title: str, body: str, data: Dict[str, str] = None) -> bool:
        """
        Send push notification to a specific user.

        Args:
            user: User instance with fcm_token set.
            title: Notification title.
            body: Notification body text.
            data: Optional key-value data payload.

        Returns:
            True if sent successfully, False otherwise.
        """
        if not user.fcm_token:
            logger.debug(f"User {user.id} has no FCM token. Skipping push notification.")
            return False

        if self._mock_mode:
            return self._log_mock(title, body, data or {}, token=user.fcm_token)

        message = self.messaging.Message(
            notification=self.messaging.Notification(
                title=title,
                body=body
            ),
            data=data or {},
            token=user.fcm_token,
            android=self.messaging.AndroidConfig(
                priority='high',
                notification=self.messaging.AndroidNotification(
                    channel_id='workerscorner_notifications',
                    sound='default'
                )
            ),
            apns=self.messaging.APNSConfig(
                payload=self.messaging.APNSPayload(
                    aps=self.messaging.Aps(sound='default', badge=1)
                )
            )
        )

        try:
            response = self.messaging.send(message)
            logger.info(f"Push notification sent to user {user.id}: {response}")
            return True
        except Exception as e:
            error_str = str(e)
            logger.error(f"Push notification failed for user {user.id}: {error_str}")

            # Token may be invalid - clear it
            if 'registration-token-not-registered' in error_str or 'invalid-registration-token' in error_str:
                logger.warning(f"Clearing invalid FCM token for user {user.id}")
                from .models import User
                try:
                    user.fcm_token = None
                    user.save(update_fields=['fcm_token'])
                except Exception as save_err:
                    logger.error(f"Failed to clear FCM token: {save_err}")
            return False

    def send_to_topic(self, topic: str, title: str, body: str,
                      data: Dict[str, str] = None) -> bool:
        """
        Send push notification to a topic.

        Args:
            topic: Topic name (e.g., 'all_providers', 'primary_providers').
            title: Notification title.
            body: Notification body text.
            data: Optional key-value data payload.

        Returns:
            True if sent successfully, False otherwise.
        """
        if self._mock_mode:
            return self._log_mock(title, body, data or {}, topic=topic)

        message = self.messaging.Message(
            notification=self.messaging.Notification(title=title, body=body),
            data=data or {},
            topic=topic
        )

        try:
            response = self.messaging.send(message)
            logger.info(f"Topic push sent to '{topic}': {response}")
            return True
        except Exception as e:
            logger.error(f"Topic push failed for '{topic}': {e}")
            return False

    def send_multicast(self, users: List[Any], title: str, body: str,
                       data: Dict[str, str] = None) -> Dict[str, int]:
        """
        Send push notification to multiple users at once.

        Args:
            users: List of User instances.
            title: Notification title.
            body: Notification body text.
            data: Optional key-value data payload.

        Returns:
            Dict with 'success_count', 'failure_count', 'invalid_tokens'.
        """
        tokens = [u.fcm_token for u in users if u.fcm_token]
        if not tokens:
            logger.debug("No valid FCM tokens for multicast send.")
            return {'success_count': 0, 'failure_count': 0, 'invalid_tokens': 0}

        if self._mock_mode:
            for user in users:
                if user.fcm_token:
                    self._log_mock(title, body, data or {}, token=user.fcm_token)
            return {'success_count': len(tokens), 'failure_count': 0, 'invalid_tokens': 0}

        message = self.messaging.MulticastMessage(
            notification=self.messaging.Notification(title=title, body=body),
            data=data or {},
            tokens=tokens
        )

        try:
            response = self.messaging.send_multicast(message)
            logger.info(
                f"Multicast sent: {response.success_count} success, "
                f"{response.failure_count} failure"
            )

            # Clear invalid tokens
            invalid_count = 0
            if response.failure_count > 0:
                from .models import User
                for idx, resp in enumerate(response.responses):
                    if not resp.success:
                        error_str = str(resp.exception) if resp.exception else ''
                        if 'registration-token-not-registered' in error_str:
                            # Find and clear the invalid token
                            invalid_token = tokens[idx]
                            try:
                                user = User.objects.get(fcm_token=invalid_token)
                                user.fcm_token = None
                                user.save(update_fields=['fcm_token'])
                                invalid_count += 1
                            except Exception as clear_err:
                                logger.error(f"Failed to clear invalid token: {clear_err}")

            return {
                'success_count': response.success_count,
                'failure_count': response.failure_count,
                'invalid_tokens': invalid_count,
            }
        except Exception as e:
            logger.error(f"Multicast push failed: {e}")
            return {'success_count': 0, 'failure_count': len(tokens), 'invalid_tokens': 0}


# ── Booking-specific notification helpers ─────────────────────────────────

def notify_booking_accepted(booking) -> bool:
    """Notify customer when worker accepts their booking."""
    service = PushNotificationService()
    return service.send_to_user(
        booking.customer,
        'Booking Accepted!',
        f'{booking.worker.first_name} has accepted your booking. Please complete payment.',
        {'type': 'BOOKING_ACCEPTED', 'bookingId': str(booking.id)}
    )


def notify_payment_received(booking) -> bool:
    """Notify worker when customer payment is confirmed."""
    service = PushNotificationService()
    return service.send_to_user(
        booking.worker,
        'Payment Received',
        f'Payment of ${booking.total_amount} received. You can start the job.',
        {'type': 'PAYMENT_RECEIVED', 'bookingId': str(booking.id)}
    )


def notify_worker_on_the_move(booking) -> bool:
    """Notify customer when worker is on the way."""
    service = PushNotificationService()
    return service.send_to_user(
        booking.customer,
        'Worker On The Way',
        f'{booking.worker.first_name} is on the way to your location.',
        {'type': 'WORKER_ON_THE_MOVE', 'bookingId': str(booking.id)}
    )


def notify_job_completed_worker(booking) -> bool:
    """Notify customer when worker marks job as complete."""
    service = PushNotificationService()
    return service.send_to_user(
        booking.customer,
        'Job Complete - Confirm Now',
        f'{booking.worker.first_name} has marked the job as complete. Please confirm and rate.',
        {'type': 'JOB_COMPLETED', 'bookingId': str(booking.id)}
    )


def notify_payment_released(booking) -> bool:
    """Notify both parties when payment is released and booking finalized."""
    service = PushNotificationService()
    worker_ok = service.send_to_user(
        booking.worker,
        'Payment Released!',
        f'${booking.payout_amount} has been released to your account.',
        {'type': 'PAYMENT_RELEASED', 'bookingId': str(booking.id)}
    )
    customer_ok = service.send_to_user(
        booking.customer,
        'Booking Complete',
        'Your booking has been finalized. Thank you!',
        {'type': 'BOOKING_FINALIZED', 'bookingId': str(booking.id)}
    )
    return worker_ok and customer_ok


def notify_new_chat_message(message, recipient) -> bool:
    """Notify recipient of a new chat message."""
    service = PushNotificationService()
    return service.send_to_user(
        recipient,
        f'New message from {message.sender.first_name}',
        message.content[:100],
        {'type': 'CHAT_MESSAGE', 'threadId': str(message.thread.id)}
    )


def notify_meeting_reminder(meeting, provider) -> bool:
    """Notify provider about an upcoming meeting."""
    service = PushNotificationService()
    from django.utils import timezone
    time_str = meeting.scheduled_at.strftime('%b %d, %Y at %I:%M %p')
    return service.send_to_user(
        provider,
        f'Upcoming Meeting: {meeting.title}',
        f'Scheduled for {time_str}. Duration: {meeting.duration_minutes}min.',
        {
            'type': 'MEETING_REMINDER',
            'meetingId': str(meeting.id),
            'meetingLink': meeting.meeting_link,
        }
    )
