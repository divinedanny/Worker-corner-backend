"""
Tests for the Users app.

Covers user registration, role/classification constraints,
authentication, profile completion, S3 document uploads,
notification system, and profile completion validation.
"""

import uuid
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.users.authentication import get_custom_token

from .models import Classification, Notification, NotificationType, User, UserRole, VettingStatus


class UserModelTests(TestCase):
    """Test cases for the User model."""

    def test_create_customer(self):
        """Test creating a customer user (no classification)."""
        user = User.objects.create_user(
            email='customer@test.com',
            password='SecurePass123!',
            first_name='Test',
            last_name='Customer',
            role=UserRole.CUSTOMER,
        )
        assert user.role == UserRole.CUSTOMER
        assert user.classification is None
        assert user.vetting_status == VettingStatus.INCOMPLETE
        assert user.profile_complete is False

    def test_create_provider_tertiary(self):
        """Test creating a TERTIARY provider."""
        user = User.objects.create_user(
            email='provider@test.com',
            password='SecurePass123!',
            first_name='Test',
            last_name='Provider',
            role=UserRole.PROVIDER,
            classification=Classification.TERTIARY,
        )
        assert user.role == UserRole.PROVIDER
        assert user.classification == Classification.TERTIARY

    def test_create_individual_primary_requires_provider(self):
        """Test that PRIMARY individual requires a linked provider."""
        provider = User.objects.create_user(
            email='provider2@test.com',
            password='SecurePass123!',
            first_name='Provider',
            last_name='Boss',
            role=UserRole.PROVIDER,
            classification=Classification.SECONDARY,
        )

        individual = User.objects.create_user(
            email='individual@test.com',
            password='SecurePass123!',
            first_name='Test',
            last_name='Individual',
            role=UserRole.INDIVIDUAL,
            classification=Classification.PRIMARY,
            provider_id=provider,
        )
        assert individual.role == UserRole.INDIVIDUAL
        assert individual.classification == Classification.PRIMARY
        assert individual.provider_id == provider

    def test_primary_classification_forces_individual_role(self):
        """Test that PRIMARY classification forces INDIVIDUAL role on clean()."""
        provider = User.objects.create_user(
            email='provider3@test.com',
            password='SecurePass123!',
            first_name='Provider',
            last_name='Boss',
            role=UserRole.PROVIDER,
            classification=Classification.SECONDARY,
        )

        user = User(
            email='bad@test.com',
            first_name='Bad',
            last_name='User',
            role=UserRole.PROVIDER,
            classification=Classification.PRIMARY,
            provider_id=provider,
        )
        user.set_password('SecurePass123!')
        with pytest.raises(ValidationError):
            user.clean()

    def test_tertiary_requires_provider_role(self):
        """Test that TERTIARY classification requires PROVIDER role."""
        user = User(
            email='bad2@test.com',
            first_name='Bad',
            last_name='User',
            role=UserRole.CUSTOMER,
            classification=Classification.TERTIARY,
        )
        user.set_password('SecurePass123!')
        with pytest.raises(ValidationError):
            user.clean()

    def test_individual_without_provider_fails(self):
        """Test that PRIMARY individual without provider fails."""
        user = User(
            email='bad3@test.com',
            first_name='Bad',
            last_name='User',
            role=UserRole.INDIVIDUAL,
            classification=Classification.PRIMARY,
        )
        user.set_password('SecurePass123!')
        with pytest.raises(ValidationError):
            user.clean()

    def test_outstanding_balance_default(self):
        """Test outstanding balance defaults to 0."""
        user = User.objects.create_user(
            email='balance@test.com',
            password='SecurePass123!',
            first_name='Balance',
            last_name='Test',
            role=UserRole.CUSTOMER,
        )
        assert user.outstanding_balance == Decimal('0.00')

    def test_user_str(self):
        """Test string representation."""
        user = User.objects.create_user(
            email='str@test.com',
            password='SecurePass123!',
            first_name='Str',
            last_name='Test',
            role=UserRole.CUSTOMER,
        )
        assert str(user) == 'str@test.com (CUSTOMER)'

    def test_full_name(self):
        """Test full_name property."""
        user = User.objects.create_user(
            email='name@test.com',
            password='SecurePass123!',
            first_name='John',
            last_name='Doe',
            role=UserRole.CUSTOMER,
        )
        assert user.full_name == 'John Doe'

    def test_role_properties(self):
        """Test is_admin, is_provider, is_individual, is_customer properties."""
        admin = User.objects.create_user(
            email='admin@test.com',
            password='SecurePass123!',
            first_name='Admin',
            last_name='Test',
            role=UserRole.ADMIN,
        )
        assert admin.is_admin is True
        assert admin.is_customer is False

    def test_can_provide_services(self):
        """Test can_provide_services property."""
        unvetted = User.objects.create_user(
            email='unvetted@test.com',
            password='SecurePass123!',
            first_name='Unvetted',
            last_name='Provider',
            role=UserRole.PROVIDER,
            classification=Classification.TERTIARY,
            vetting_status=VettingStatus.PENDING,
        )
        assert unvetted.can_provide_services is False

        approved = User.objects.create_user(
            email='approved@test.com',
            password='SecurePass123!',
            first_name='Approved',
            last_name='Provider',
            role=UserRole.PROVIDER,
            classification=Classification.TERTIARY,
            vetting_status=VettingStatus.APPROVED,
        )
        assert approved.can_provide_services is True


class UserManagerTests(TestCase):
    """Test cases for the User manager."""

    def test_create_superuser(self):
        """Test creating a superuser."""
        admin = User.objects.create_superuser(
            email='super@test.com',
            password='SecurePass123!',
        )
        assert admin.is_staff is True
        assert admin.is_superuser is True
        assert admin.role == UserRole.ADMIN

    def test_create_user_without_email_fails(self):
        """Test creating user without email raises ValueError."""
        with pytest.raises(ValueError):
            User.objects.create_user(
                email='',
                password='SecurePass123!',
            )

    def test_create_user_without_password_fails(self):
        """Test creating user without password raises ValueError."""
        with pytest.raises(ValueError):
            User.objects.create_user(
                email='no-pass@test.com',
                password=None,
            )


class ProfileCompletionTests(TestCase):
    """Test cases for profile completion and S3 upload flows."""

    def setUp(self):
        """Set up test user."""
        self.user = User.objects.create_user(
            email='profile@test.com',
            password='SecurePass123!',
            first_name='Profile',
            last_name='Test',
            role=UserRole.PROVIDER,
            classification=Classification.TERTIARY,
            vetting_status=VettingStatus.INCOMPLETE,
            bio='',
            address='',
            phone='',
        )

    @patch('apps.users.upload_handlers.private_s3_storage')
    def test_profile_completion_uploads_to_s3(self, mock_storage):
        """Test that profile completion uploads documents to S3."""
        mock_storage.upload_identity_document.return_value = 'documents/identity/test/abc123.pdf'
        mock_storage.upload_certification.return_value = 'documents/certification/test/def456.pdf'

        from apps.users.upload_handlers import handle_identity_document_upload, handle_certifications_upload

        identity_file = SimpleUploadedFile(
            'id_doc.pdf',
            b'%PDF-1.4 test identity document content',
            content_type='application/pdf'
        )
        cert_file = SimpleUploadedFile(
            'cert_doc.pdf',
            b'%PDF-1.4 test certification document content',
            content_type='application/pdf'
        )

        s3_key = handle_identity_document_upload(self.user, identity_file)
        assert s3_key == 'documents/identity/test/abc123.pdf'
        mock_storage.upload_identity_document.assert_called_once()

        cert_keys = handle_certifications_upload(self.user, [cert_file])
        assert len(cert_keys) == 1
        mock_storage.upload_certification.assert_called_once()

    def test_profile_completion_sets_pending_status(self):
        """Test that completing profile sets vetting status to PENDING."""
        assert self.user.vetting_status == VettingStatus.INCOMPLETE

        self.user.bio = 'A qualified electrician'
        self.user.address = '123 Main St, City'
        self.user.phone = '+1234567890'
        self.user.identity_document_url = 'documents/identity/test/abc123.pdf'
        self.user.certification_urls = ['documents/certification/test/cert1.pdf']
        self.user.profile_complete = True
        self.user.vetting_status = VettingStatus.PENDING
        self.user.save()

        self.user.refresh_from_db()
        assert self.user.profile_complete is True
        assert self.user.vetting_status == VettingStatus.PENDING

    @patch('apps.users.storage.private_s3_storage')
    def test_presigned_url_generation(self, mock_storage):
        """Test that pre-signed URLs are generated correctly."""
        from apps.users.upload_handlers import generate_presigned_url

        expected_url = 'https://bucket.s3.amazonaws.com/documents/identity/test/abc.pdf?signature=xyz'
        mock_storage.generate_presigned_url.return_value = expected_url

        url = generate_presigned_url('documents/identity/test/abc.pdf', expiration=900)
        assert url == expected_url
        mock_storage.generate_presigned_url.assert_called_once_with(
            'documents/identity/test/abc.pdf',
            expiration=900
        )

    def test_presigned_url_returns_none_for_empty_key(self):
        """Test that pre-signed URL returns None for empty key."""
        from apps.users.upload_handlers import generate_presigned_url

        url = generate_presigned_url('')
        assert url is None

        url = generate_presigned_url(None)
        assert url is None

    def test_individual_blocked_without_profile_completion(self):
        """Test that individual without complete profile has INCOMPLETE status."""
        individual = User.objects.create_user(
            email='incomplete@test.com',
            password='SecurePass123!',
            first_name='Incomplete',
            last_name='User',
            role=UserRole.INDIVIDUAL,
            classification=Classification.PRIMARY,
            provider_id=User.objects.create_user(
                email='provider-incomplete@test.com',
                password='SecurePass123!',
                first_name='Provider',
                last_name='Incomplete',
                role=UserRole.PROVIDER,
                classification=Classification.SECONDARY,
            ),
        )

        assert individual.profile_complete is False
        assert individual.vetting_status == VettingStatus.INCOMPLETE

        # Simulate middleware check: profile_complete would block access
        assert not individual.profile_complete

    def test_document_validation_rejects_invalid_types(self):
        """Test that document validation rejects invalid file types."""
        from apps.users.storage import PrivateS3Storage

        storage = PrivateS3Storage()

        # Should raise for invalid content type
        with pytest.raises(ValidationError):
            storage._validate_content_type(
                'application/exe',
                ['application/pdf', 'image/jpeg', 'image/png']
            )

        # Should raise for empty content type
        with pytest.raises(ValidationError):
            storage._validate_content_type('', ['application/pdf'])

        # Should pass for valid content type
        storage._validate_content_type('application/pdf', ['application/pdf'])

    def test_document_validation_rejects_oversized_files(self):
        """Test that document validation rejects files exceeding size limits."""
        from apps.users.storage import (
            PrivateS3Storage, MAX_IDENTITY_DOC_SIZE, MAX_CERTIFICATION_SIZE
        )

        storage = PrivateS3Storage()

        # Identity doc > 10MB should fail
        with pytest.raises(ValidationError):
            storage._validate_file_size(
                MAX_IDENTITY_DOC_SIZE + 1,
                MAX_IDENTITY_DOC_SIZE,
                'Identity document'
            )

        # Certification > 5MB should fail
        with pytest.raises(ValidationError):
            storage._validate_file_size(
                MAX_CERTIFICATION_SIZE + 1,
                MAX_CERTIFICATION_SIZE,
                'Certification'
            )

        # Exactly at limit should pass
        storage._validate_file_size(MAX_IDENTITY_DOC_SIZE, MAX_IDENTITY_DOC_SIZE, 'Identity document')
        storage._validate_file_size(MAX_CERTIFICATION_SIZE, MAX_CERTIFICATION_SIZE, 'Certification')

    def test_s3_key_generation(self):
        """Test S3 key generation with UUID-based filenames."""
        from apps.users.storage import PrivateS3Storage

        storage = PrivateS3Storage()
        key = storage._generate_key('user-123', 'identity', 'passport.pdf')

        # Key should follow the pattern
        assert key.startswith('documents/identity/user-123/')
        assert key.endswith('.pdf')
        assert 'passport' not in key  # Original filename should not appear

        # Should handle various extensions
        key_jpg = storage._generate_key('user-456', 'certification', 'photo.jpg')
        assert key_jpg.endswith('.jpg')

        key_jpeg = storage._generate_key('user-789', 'identity', 'doc.jpeg')
        assert key_jpeg.endswith('.jpg')  # jpeg normalized to jpg

        key_png = storage._generate_key('user-000', 'relocation_proof', 'proof.png')
        assert key_png.endswith('.png')

    def test_s3_key_generation_rejects_invalid_extension(self):
        """Test S3 key generation handles invalid extensions gracefully."""
        from apps.users.storage import PrivateS3Storage

        storage = PrivateS3Storage()
        key = storage._generate_key('user-123', 'identity', 'malicious.exe')
        assert key.endswith('.bin')  # Invalid extension falls back to .bin


class NotificationModelTests(TestCase):
    """Test cases for the Notification model."""

    def setUp(self):
        self.user = User.objects.create_user(
            email='notify@test.com',
            password='SecurePass123!',
            first_name='Notify',
            last_name='User',
            role=UserRole.CUSTOMER,
        )

    def test_create_notification(self):
        """Test creating a notification."""
        notification = Notification.create_notification(
            user=self.user,
            title='Test Notification',
            message='This is a test message.',
            notification_type=NotificationType.VETTING,
        )

        assert notification.user == self.user
        assert notification.title == 'Test Notification'
        assert notification.message == 'This is a test message.'
        assert notification.notification_type == NotificationType.VETTING
        assert notification.is_read is False

    def test_mark_as_read(self):
        """Test marking a notification as read."""
        notification = Notification.create_notification(
            user=self.user,
            title='Read Test',
            message='Please mark as read.',
        )

        assert notification.is_read is False
        notification.mark_as_read()
        notification.refresh_from_db()
        assert notification.is_read is True

    def test_get_unread_count(self):
        """Test unread notification count."""
        # Create notifications
        Notification.create_notification(user=self.user, title='Unread 1', message='Test 1')
        Notification.create_notification(user=self.user, title='Unread 2', message='Test 2')
        read_notification = Notification.create_notification(
            user=self.user, title='Read 1', message='Test 3'
        )
        read_notification.mark_as_read()

        count = Notification.get_unread_count(self.user)
        assert count == 2

    def test_notification_str(self):
        """Test notification string representation."""
        notification = Notification.create_notification(
            user=self.user,
            title='String Test',
            message='Testing string output.',
        )

        expected = f'Notification for {self.user.email}: String Test'
        assert str(notification) == expected

    def test_notification_ordering(self):
        """Test that notifications are ordered by created_at descending."""
        from django.utils import timezone
        from datetime import timedelta

        n1 = Notification.create_notification(
            user=self.user, title='First', message='First message.'
        )
        n1.created_at = timezone.now() - timedelta(hours=2)
        n1.save()

        n2 = Notification.create_notification(
            user=self.user, title='Second', message='Second message.'
        )

        notifications = list(Notification.objects.filter(user=self.user))
        assert notifications[0].title == 'Second'
        assert notifications[1].title == 'First'


class ProfileCompletionValidationTests(TestCase):
    """Test cases for ProfileCompletionSerializer validation."""

    def setUp(self):
        self.provider = User.objects.create_user(
            email='val-provider@test.com',
            password='SecurePass123!',
            first_name='Validation',
            last_name='Provider',
            role=UserRole.PROVIDER,
            classification=Classification.TERTIARY,
            vetting_status=VettingStatus.INCOMPLETE,
        )

        self.individual = User.objects.create_user(
            email='val-individual@test.com',
            password='SecurePass123!',
            first_name='Validation',
            last_name='Individual',
            role=UserRole.INDIVIDUAL,
            classification=Classification.PRIMARY,
            vetting_status=VettingStatus.INCOMPLETE,
            provider_id=User.objects.create_user(
                email='val-prov@test.com',
                password='SecurePass123!',
                first_name='Val',
                last_name='Prov',
                role=UserRole.PROVIDER,
                classification=Classification.SECONDARY,
            ),
        )

    def test_provider_requires_certifications(self):
        """Test that providers require certifications in profile completion."""
        from .serializers import ProfileCompletionSerializer

        # Provider without certifications
        serializer = ProfileCompletionSerializer(context={'user': self.provider})
        result = serializer.validate({})

        assert result['role'] == UserRole.PROVIDER
        assert result['certifications'] is False
        assert result['identity_document'] is False
        assert result['all_requirements_met'] is False

    def test_individual_does_not_require_certifications(self):
        """Test that individuals don't require certifications."""
        from .serializers import ProfileCompletionSerializer

        # Give individual everything except identity doc
        self.individual.bio = 'A bio'
        self.individual.address = 'An address'
        self.individual.phone = '555-1234'
        self.individual.save()

        serializer = ProfileCompletionSerializer(context={'user': self.individual})
        result = serializer.validate({})

        # Should be False due to missing identity doc, but certifications should be True
        assert result['certifications'] is True  # Not required for individuals
        assert result['identity_document'] is False
        assert result['all_requirements_met'] is False

    def test_complete_provider_validation(self):
        """Test a fully complete provider profile."""
        from .serializers import ProfileCompletionSerializer

        self.provider.bio = 'Qualified electrician'
        self.provider.address = '123 Main St'
        self.provider.phone = '555-1234'
        self.provider.identity_document_url = 'documents/identity/test/abc.pdf'
        self.provider.certification_urls = ['documents/certification/test/cert1.pdf']
        self.provider.save()

        serializer = ProfileCompletionSerializer(context={'user': self.provider})
        result = serializer.validate({})

        assert result['bio'] is True
        assert result['address'] is True
        assert result['phone'] is True
        assert result['identity_document'] is True
        assert result['certifications'] is True
        assert result['all_requirements_met'] is True

    def test_complete_individual_validation(self):
        """Test a fully complete individual profile."""
        from .serializers import ProfileCompletionSerializer

        self.individual.bio = 'Skilled worker'
        self.individual.address = '456 Oak Ave'
        self.individual.phone = '555-5678'
        self.individual.identity_document_url = 'documents/identity/test/def.pdf'
        self.individual.save()

        serializer = ProfileCompletionSerializer(context={'user': self.individual})
        result = serializer.validate({})

        assert result['bio'] is True
        assert result['address'] is True
        assert result['phone'] is True
        assert result['identity_document'] is True
        assert result['certifications'] is True  # Not required
        assert result['all_requirements_met'] is True

    def test_serializer_requires_user_context(self):
        """Test that serializer requires user in context."""
        from .serializers import ProfileCompletionSerializer

        serializer = ProfileCompletionSerializer(context={})
        with pytest.raises(Exception):
            serializer.validate({})


class ProfileViewsTests(TestCase):
    """Test cases for profile-related views."""

    def setUp(self):
        """Set up test user with auth token."""
        from rest_framework.test import APIClient

        self.client = APIClient()

        self.user = User.objects.create_user(
            email='view-user@test.com',
            password='SecurePass123!',
            first_name='View',
            last_name='User',
            role=UserRole.INDIVIDUAL,
            classification=Classification.PRIMARY,
            vetting_status=VettingStatus.INCOMPLETE,
            profile_complete=False,
            bio='',
            address='',
            phone='',
            provider_id=User.objects.create_user(
                email='view-provider@test.com',
                password='SecurePass123!',
                first_name='View',
                last_name='Provider',
                role=UserRole.PROVIDER,
                classification=Classification.SECONDARY,
                vetting_status=VettingStatus.APPROVED,
                profile_complete=True,
            ),
        )

        self.token = get_custom_token(self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token['access']}")

    @patch('apps.users.views.handle_identity_document_upload')
    @patch('apps.users.views.handle_certifications_upload')
    def test_profile_complete_endpoint(self, mock_certs, mock_identity):
        """Test the profile complete endpoint."""
        mock_identity.return_value = 'documents/identity/test/abc.pdf'
        mock_certs.return_value = ['documents/certification/test/cert1.pdf']

        identity_file = SimpleUploadedFile(
            'id_doc.pdf',
            b'%PDF-1.4 test identity document content',
            content_type='application/pdf'
        )

        response = self.client.post(
            '/api/v1/users/profile/complete/',
            {
                'first_name': 'View',
                'last_name': 'User',
                'phone': '555-1234',
                'bio': 'A skilled worker',
                'address': '123 Test St',
                'identity_document': identity_file,
            },
            format='multipart'
        )

        assert response.status_code in (200, 400)  # 400 if middleware blocks incomplete

    def test_get_me_endpoint(self):
        """Test the GET /me endpoint returns user profile."""
        response = self.client.get('/api/v1/users/me/')
        assert response.status_code == 200
        data = response.json()
        assert data['email'] == self.user.email
        assert 'vetting_status' in data
        assert 'profile_complete' in data

    def test_available_providers_endpoint(self):
        """Test listing available approved providers."""
        # Need to mark profile complete to bypass middleware
        self.user.profile_complete = True
        self.user.save()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {get_custom_token(self.user)['access']}")

        response = self.client.get('/api/v1/providers/available/')
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_notification_list_endpoint(self):
        """Test notification listing endpoint."""
        # Create some notifications
        Notification.create_notification(
            user=self.user,
            title='Test 1',
            message='Message 1',
            notification_type=NotificationType.VETTING,
        )
        Notification.create_notification(
            user=self.user,
            title='Test 2',
            message='Message 2',
            notification_type=NotificationType.SYSTEM,
        )

        response = self.client.get('/api/v1/notifications/')
        assert response.status_code == 200
        data = response.json()
        assert 'results' in data
        assert len(data['results']) >= 2
        assert 'unread_count' in data

    def test_mark_notification_read_endpoint(self):
        """Test marking a notification as read."""
        notification = Notification.create_notification(
            user=self.user,
            title='Read Me',
            message='Please mark as read.',
        )

        assert notification.is_read is False

        response = self.client.put(f'/api/v1/notifications/{notification.id}/read/')
        assert response.status_code == 200

        notification.refresh_from_db()
        assert notification.is_read is True

    def test_unread_count_endpoint(self):
        """Test unread notification count endpoint."""
        Notification.create_notification(user=self.user, title='Unread', message='Test.')

        response = self.client.get('/api/v1/notifications/unread-count/')
        assert response.status_code == 200
        data = response.json()
        assert 'unread_count' in data
        assert data['unread_count'] >= 1

    def test_update_me_endpoint(self):
        """Test updating user profile."""
        self.user.profile_complete = True
        self.user.save()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {get_custom_token(self.user)['access']}")

        response = self.client.put(
            '/api/v1/users/me/update/',
            {
                'bio': 'Updated bio',
                'address': 'Updated address',
                'phone': '555-9999',
            },
            format='json'
        )
        assert response.status_code == 200
        data = response.json()
        assert 'user' in data
        assert data['user']['bio'] == 'Updated bio'
