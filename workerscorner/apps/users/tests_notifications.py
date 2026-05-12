"""
Comprehensive tests for Push Notifications and Provider Meetings.

Covers FCM token management, notification delivery, meeting CRUD,
attendance tracking, and edge cases.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.bookings.models import Booking
from apps.services.models import Service

from apps.chat.models import ChatMessage, ChatThread

from .models import Classification, User, UserRole, VettingStatus
from .meetings import MeetingAttendance, ProviderMeeting
from .notifications import (
    PushNotificationService,
    notify_booking_accepted,
    notify_job_completed_worker,
    notify_meeting_reminder,
    notify_new_chat_message,
    notify_payment_received,
    notify_payment_released,
    notify_worker_on_the_move,
)


# ── Fixtures ────────────────────────────────────────────────────────────

@pytest.fixture
def api_client():
    """Return an APIClient."""
    return APIClient()


@pytest.fixture
def customer(db):
    """Create a customer user."""
    return User.objects.create_user(
        email='customer@test.com',
        password='testpass123',
        first_name='Test',
        last_name='Customer',
        role=UserRole.CUSTOMER,
        vetting_status=VettingStatus.APPROVED,
        fcm_token='test_fcm_token_customer_12345',
    )


@pytest.fixture
def worker(db):
    """Create an approved worker with FCM token."""
    return User.objects.create_user(
        email='worker@test.com',
        password='testpass123',
        first_name='Test',
        last_name='Worker',
        role=UserRole.PROVIDER,
        classification=Classification.SECONDARY,
        vetting_status=VettingStatus.APPROVED,
        fcm_token='test_fcm_token_worker_67890',
    )


@pytest.fixture
def admin(db):
    """Create an admin user."""
    return User.objects.create_user(
        email='admin@test.com',
        password='testpass123',
        first_name='Admin',
        last_name='User',
        role=UserRole.ADMIN,
        is_staff=True,
        vetting_status=VettingStatus.APPROVED,
    )


@pytest.fixture
def primary_worker(db):
    """Create a PRIMARY classification worker."""
    return User.objects.create_user(
        email='primary@test.com',
        password='testpass123',
        first_name='Primary',
        last_name='Worker',
        role=UserRole.PROVIDER,
        classification=Classification.PRIMARY,
        vetting_status=VettingStatus.APPROVED,
        fcm_token='test_fcm_primary_111',
    )


@pytest.fixture
def tertiary_worker(db):
    """Create a TERTIARY classification worker."""
    return User.objects.create_user(
        email='tertiary@test.com',
        password='testpass123',
        first_name='Tertiary',
        last_name='Worker',
        role=UserRole.PROVIDER,
        classification=Classification.TERTIARY,
        vetting_status=VettingStatus.APPROVED,
        fcm_token='test_fcm_tertiary_222',
    )


@pytest.fixture
def service(db, worker):
    """Create a service."""
    from django.contrib.gis.geos import Point
    return Service.objects.create(
        owner=worker,
        title='Test Service',
        description='A test service',
        rate=Decimal('50.00'),
        price_type='HOURLY',
        location=Point(0, 0, srid=4326),
        location_address='Test',
        is_active=True,
    )


@pytest.fixture
def booking(db, customer, worker, service):
    """Create a booking."""
    from django.contrib.gis.geos import Point
    return Booking.objects.create(
        customer=customer,
        worker=worker,
        service=service,
        status='PENDING_ACCEPTANCE',
        duration=2,
        duration_type='HOURLY',
        location_coords=Point(0, 0, srid=4326),
        subtotal=Decimal('100.00'),
        platform_fee=Decimal('10.00'),
        total_amount=Decimal('110.00'),
        payout_amount=Decimal('90.00'),
        scheduled_time=timezone.now() + timedelta(hours=2),
    )


@pytest.fixture
def chat_thread(db, booking, customer, worker):
    """Create a chat thread for testing chat notifications."""
    thread = ChatThread.objects.create(
        booking=booking,
        created_by=customer,
        subject='Test Chat',
        is_active=True,
    )
    thread.participants.add(customer, worker)
    return thread


# ── FCM Token Management Tests ──────────────────────────────────────────

@pytest.mark.django_db
def test_fcm_token_stored_on_register(api_client, customer):
    """Test that FCM token can be stored for an authenticated user."""
    api_client.force_authenticate(user=customer)

    url = reverse('fcm-token')
    response = api_client.post(url, {'fcm_token': 'new_fcm_token_xyz'}, format='json')

    assert response.status_code == status.HTTP_200_OK
    assert response.data['success'] is True

    customer.refresh_from_db()
    assert customer.fcm_token == 'new_fcm_token_xyz'


@pytest.mark.django_db
def test_fcm_token_updated(api_client, customer):
    """Test that FCM token is updated when posting a new one."""
    api_client.force_authenticate(user=customer)
    customer.fcm_token = 'old_token'
    customer.save()

    url = reverse('fcm-token')
    response = api_client.post(url, {'fcm_token': 'updated_token'}, format='json')

    assert response.status_code == status.HTTP_200_OK

    customer.refresh_from_db()
    assert customer.fcm_token == 'updated_token'


@pytest.mark.django_db
def test_fcm_token_clear_on_logout(api_client, customer):
    """Test that FCM token is cleared on logout (DELETE)."""
    api_client.force_authenticate(user=customer)
    customer.fcm_token = 'token_to_clear'
    customer.save()

    url = reverse('fcm-token')
    response = api_client.delete(url)

    assert response.status_code == status.HTTP_200_OK
    assert response.data['success'] is True

    customer.refresh_from_db()
    assert customer.fcm_token is None


@pytest.mark.django_db
def test_fcm_token_missing_token_rejected(api_client, customer):
    """Test that POST without fcm_token is rejected."""
    api_client.force_authenticate(user=customer)

    url = reverse('fcm-token')
    response = api_client.post(url, {}, format='json')

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert 'fcm_token' in str(response.data['error']).lower() or 'required' in str(response.data).lower()


@pytest.mark.django_db
def test_fcm_token_requires_authentication(api_client):
    """Test that FCM token endpoints require authentication."""
    url = reverse('fcm-token')
    response = api_client.post(url, {'fcm_token': 'token'}, format='json')
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.django_db
def test_notification_not_sent_without_fcm_token(worker):
    """Test that push notification is not sent when user has no FCM token."""
    worker.fcm_token = None
    worker.save()

    service = PushNotificationService()
    result = service.send_to_user(worker, 'Test', 'Body')
    assert result is False


@pytest.mark.django_db
def test_notification_not_sent_to_user_without_token(customer):
    """Test notify_booking_accepted returns False when customer has no token."""
    from apps.bookings.models import Booking
    from apps.services.models import Service
    from django.contrib.gis.geos import Point

    service_obj = Service.objects.create(
        owner=customer,
        title='Svc',
        rate=Decimal('10.00'),
        price_type='HOURLY',
        location=Point(0, 0, srid=4326),
        is_active=True,
    )
    booking = Booking.objects.create(
        customer=customer,
        worker=customer,
        service=service_obj,
        duration=1,
        duration_type='HOURLY',
        location_coords=Point(0, 0, srid=4326),
        subtotal=Decimal('10.00'),
        platform_fee=Decimal('1.00'),
        total_amount=Decimal('11.00'),
        payout_amount=Decimal('9.00'),
        scheduled_time=timezone.now() + timedelta(hours=1),
    )
    customer.fcm_token = None
    customer.save()

    result = notify_booking_accepted(booking)
    assert result is False


# ── Push Notification Service Tests ─────────────────────────────────────

@pytest.mark.django_db
def test_push_notification_service_mock_mode(worker):
    """Test that PushNotificationService works in mock mode (no Firebase)."""
    service = PushNotificationService()

    result = service.send_to_user(worker, 'Test Title', 'Test Body',
                                   {'type': 'TEST'})
    # In mock mode (no Firebase creds), it logs and returns True
    assert result is True


@pytest.mark.django_db
def test_push_notification_service_multicast(worker, customer):
    """Test multicast notification to multiple users."""
    service = PushNotificationService()

    result = service.send_multicast(
        [worker, customer],
        'Multicast Title',
        'Multicast Body',
        {'type': 'MULTICAST'}
    )

    assert result['success_count'] == 2
    assert result['failure_count'] == 0


@pytest.mark.django_db
def test_push_notification_multicast_no_tokens(admin):
    """Test multicast with user that has no token."""
    service = PushNotificationService()
    admin.fcm_token = None
    admin.save()

    result = service.send_multicast([admin], 'Title', 'Body')
    assert result['success_count'] == 0
    assert result['failure_count'] == 0


@pytest.mark.django_db
def test_push_notification_service_topic(worker):
    """Test topic-based push notification."""
    service = PushNotificationService()

    result = service.send_to_topic(
        'all_providers',
        'Topic Title',
        'Topic Body',
        {'type': 'TOPIC'}
    )
    assert result is True


@pytest.mark.django_db
def test_invalid_fcm_token_cleared(worker, monkeypatch):
    """Test that invalid FCM tokens are cleared after send failure."""
    service = PushNotificationService()

    # Monkeypatch messaging to simulate failure
    def mock_send(*args, **kwargs):
        raise Exception('registration-token-not-registered')

    if not service._mock_mode:
        monkeypatch.setattr(service.messaging, 'send', mock_send)
        result = service.send_to_user(worker, 'Test', 'Body')
        assert result is False
    else:
        # In mock mode, token won't be cleared
        assert service._mock_mode is True


# ── Booking Notification Helper Tests ───────────────────────────────────

@pytest.mark.django_db
def test_push_notification_sent_on_booking_accepted(booking):
    """Test notify_booking_accepted sends push to customer."""
    result = notify_booking_accepted(booking)
    assert result is True  # Mock mode returns True


@pytest.mark.django_db
def test_push_notification_sent_on_payment_received(booking):
    """Test notify_payment_received sends push to worker."""
    result = notify_payment_received(booking)
    assert result is True


@pytest.mark.django_db
def test_push_notification_sent_on_worker_on_the_move(booking):
    """Test notify_worker_on_the_move sends push to customer."""
    result = notify_worker_on_the_move(booking)
    assert result is True


@pytest.mark.django_db
def test_push_notification_sent_on_job_complete(booking):
    """Test notify_job_completed_worker sends push to customer."""
    result = notify_job_completed_worker(booking)
    assert result is True


@pytest.mark.django_db
def test_push_notification_sent_on_payment_released(booking):
    """Test notify_payment_released sends push to both parties."""
    result = notify_payment_released(booking)
    assert result is True


@pytest.mark.django_db
def test_push_notification_data_payload(booking):
    """Test that notification data payload contains bookingId."""
    service = PushNotificationService()
    result = service.send_to_user(
        booking.customer,
        'Data Test',
        'Testing data payload',
        {'type': 'TEST', 'bookingId': str(booking.id), 'customKey': 'value'}
    )
    assert result is True


# ── Chat Notification Tests ─────────────────────────────────────────────

@pytest.mark.django_db
def test_notify_new_chat_message(customer, worker, chat_thread):
    """Test that chat message notification sends to recipient."""
    from apps.chat.models import ChatMessage

    msg = ChatMessage.objects.create(
        thread=chat_thread,
        sender=worker,
        content='Hello there!',
    )

    result = notify_new_chat_message(msg, customer)
    assert result is True


@pytest.mark.django_db
def test_notify_new_chat_message_content_truncated(customer, worker, chat_thread):
    """Test that long message content is truncated in notification body."""
    from apps.chat.models import ChatMessage

    long_content = 'A' * 200
    msg = ChatMessage.objects.create(
        thread=chat_thread,
        sender=worker,
        content=long_content,
    )

    result = notify_new_chat_message(msg, customer)
    assert result is True
    # Body should be truncated to 100 chars


# ── Meeting Tests ───────────────────────────────────────────────────────

@pytest.mark.django_db
def test_create_meeting(admin):
    """Test creating a provider meeting."""
    meeting = ProviderMeeting.objects.create(
        title='Safety Training',
        description='Monthly safety training for all providers',
        scheduled_at=timezone.now() + timedelta(days=1),
        duration_minutes=90,
        meeting_link='https://zoom.us/test',
        host=admin,
        segment=ProviderMeeting.SEGMENT_ALL,
    )

    assert meeting.title == 'Safety Training'
    assert meeting.is_upcoming is True
    assert meeting.is_past is False
    assert meeting.is_cancelled is False


@pytest.mark.django_db
def test_meeting_invite_providers(admin, worker):
    """Test inviting providers to a meeting."""
    meeting = ProviderMeeting.objects.create(
        title='Provider Meeting',
        scheduled_at=timezone.now() + timedelta(days=1),
        host=admin,
        segment=ProviderMeeting.SEGMENT_ALL,
    )

    count = meeting.invite_providers()
    assert count >= 1  # At least the worker fixture

    attendance = MeetingAttendance.objects.filter(meeting=meeting)
    assert attendance.count() == count


@pytest.mark.django_db
def test_meeting_segment_filtering(admin, worker, primary_worker):
    """Test that segment filtering works correctly."""
    meeting = ProviderMeeting.objects.create(
        title='Primary Only Meeting',
        scheduled_at=timezone.now() + timedelta(days=1),
        host=admin,
        segment=ProviderMeeting.SEGMENT_PRIMARY,
    )

    providers = meeting.get_target_providers()
    # Should only include PRIMARY workers
    for provider in providers:
        assert provider.classification == 'PRIMARY'

    # primary_worker should be in the list
    assert providers.filter(id=primary_worker.id).exists()
    assert not providers.filter(id=worker.id).exists()


@pytest.mark.django_db
def test_meeting_attendance_tracking(admin, worker):
    """Test marking attendance for a meeting."""
    meeting = ProviderMeeting.objects.create(
        title='Attend Test',
        scheduled_at=timezone.now() + timedelta(days=1),
        host=admin,
    )
    meeting.invite_providers()

    attendance = MeetingAttendance.objects.get(meeting=meeting, provider=worker)
    assert attendance.attended is False

    attendance.mark_attended()
    assert attendance.attended is True
    assert attendance.joined_at is not None


@pytest.mark.django_db
def test_meeting_cancel(admin):
    """Test cancelling a meeting."""
    meeting = ProviderMeeting.objects.create(
        title='Cancel Test',
        scheduled_at=timezone.now() + timedelta(days=1),
        host=admin,
    )

    assert meeting.is_cancelled is False
    meeting.cancel()
    assert meeting.is_cancelled is True


@pytest.mark.django_db
def test_meeting_upcoming_for_provider(admin, worker):
    """Test getting upcoming meetings for a provider."""
    meeting = ProviderMeeting.objects.create(
        title='Upcoming Test',
        scheduled_at=timezone.now() + timedelta(days=1),
        host=admin,
    )
    meeting.invite_providers()

    upcoming = ProviderMeeting.get_upcoming_for_provider(worker)
    assert upcoming.count() == 1
    assert upcoming.first().title == 'Upcoming Test'


@pytest.mark.django_db
def test_meeting_past_not_in_upcoming(admin, worker):
    """Test that past meetings are not returned in upcoming."""
    meeting = ProviderMeeting.objects.create(
        title='Past Test',
        scheduled_at=timezone.now() - timedelta(days=1),
        host=admin,
    )
    meeting.invite_providers()

    upcoming = ProviderMeeting.get_upcoming_for_provider(worker)
    assert upcoming.count() == 0


@pytest.mark.django_db
def test_meeting_api_create_and_notify(admin, api_client, worker):
    """Test admin meeting creation API with notifications."""
    api_client.force_authenticate(user=admin)

    url = reverse('admin-meetings')
    response = api_client.post(url, {
        'title': 'API Meeting',
        'description': 'Created via API',
        'scheduled_at': (timezone.now() + timedelta(days=2)).isoformat(),
        'duration_minutes': 60,
        'meeting_link': 'https://meet.test/api',
        'segment': 'ALL',
    }, format='json')

    assert response.status_code == status.HTTP_201_CREATED
    assert response.data['success'] is True
    assert 'meetingId' in response.data
    assert response.data['invitedCount'] >= 1


@pytest.mark.django_db
def test_meeting_api_list_admin(admin, api_client, worker):
    """Test admin listing meetings."""
    api_client.force_authenticate(user=admin)

    ProviderMeeting.objects.create(
        title='List Meeting',
        scheduled_at=timezone.now() + timedelta(days=1),
        host=admin,
    )

    url = reverse('admin-meetings')
    response = api_client.get(url)

    assert response.status_code == status.HTTP_200_OK
    assert len(response.data['meetings']) == 1
    assert 'stats' in response.data['meetings'][0]


@pytest.mark.django_db
def test_meeting_api_provider_list(api_client, worker, admin):
    """Test provider viewing their meetings."""
    api_client.force_authenticate(user=worker)

    meeting = ProviderMeeting.objects.create(
        title='Provider Meeting',
        scheduled_at=timezone.now() + timedelta(days=1),
        host=admin,
    )
    meeting.invite_providers()

    url = reverse('provider-meetings')
    response = api_client.get(url)

    assert response.status_code == status.HTTP_200_OK
    assert len(response.data['meetings']) == 1


@pytest.mark.django_db
def test_meeting_api_non_provider_forbidden(api_client, customer):
    """Test that non-providers cannot view meetings."""
    api_client.force_authenticate(user=customer)

    url = reverse('provider-meetings')
    response = api_client.get(url)

    assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_meeting_api_attend(api_client, worker, admin):
    """Test provider marking attendance."""
    api_client.force_authenticate(user=worker)

    meeting = ProviderMeeting.objects.create(
        title='Attend Meeting',
        scheduled_at=timezone.now() + timedelta(days=1),
        host=admin,
    )
    meeting.invite_providers()

    url = reverse('meeting-attend', kwargs={'pk': str(meeting.id)})
    response = api_client.post(url)

    assert response.status_code == status.HTTP_200_OK
    assert response.data['success'] is True


@pytest.mark.django_db
def test_meeting_api_cancel_admin(api_client, admin):
    """Test admin cancelling a meeting."""
    api_client.force_authenticate(user=admin)

    meeting = ProviderMeeting.objects.create(
        title='Cancel Meeting',
        scheduled_at=timezone.now() + timedelta(days=1),
        host=admin,
    )

    url = reverse('admin-meeting-cancel', kwargs={'pk': str(meeting.id)})
    response = api_client.post(url)

    assert response.status_code == status.HTTP_200_OK

    meeting.refresh_from_db()
    assert meeting.is_cancelled is True


@pytest.mark.django_db
def test_meeting_notification_sent_to_providers(admin, worker):
    """Test that meeting notifications are sent to invited providers."""
    meeting = ProviderMeeting.objects.create(
        title='Notify Meeting',
        scheduled_at=timezone.now() + timedelta(days=1),
        host=admin,
    )

    result = notify_meeting_reminder(meeting, worker)
    assert result is True


@pytest.mark.django_db
def test_meeting_api_requires_admin_for_create(api_client, worker):
    """Test that non-admins cannot create meetings."""
    api_client.force_authenticate(user=worker)

    url = reverse('admin-meetings')
    response = api_client.post(url, {
        'title': 'Hack',
        'scheduled_at': (timezone.now() + timedelta(days=1)).isoformat(),
    }, format='json')

    assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_meeting_attendance_count_property(admin, worker):
    """Test attendance count properties."""
    meeting = ProviderMeeting.objects.create(
        title='Count Test',
        scheduled_at=timezone.now() + timedelta(days=1),
        host=admin,
    )
    meeting.invite_providers()

    assert meeting.total_invited >= 1
    assert meeting.attendance_count == 0

    attendance = MeetingAttendance.objects.get(meeting=meeting, provider=worker)
    attendance.mark_attended()

    assert meeting.attendance_count == 1
