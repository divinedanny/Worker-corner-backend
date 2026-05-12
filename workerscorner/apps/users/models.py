"""
Users models for WorkersCorner.

Contains the custom User model with role-based classification, vetting status,
notification system, and all user-related fields for the multi-tiered service marketplace.
"""

import uuid
from decimal import Decimal

from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.contrib.gis.db import models as gis_models
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

from .managers import UserManager


class UserRole(models.TextChoices):
    """User role choices."""
    ADMIN = 'ADMIN', _('Admin')
    PROVIDER = 'PROVIDER', _('Provider')
    INDIVIDUAL = 'INDIVIDUAL', _('Individual')
    CUSTOMER = 'CUSTOMER', _('Customer')


class Classification(models.TextChoices):
    """Business classification tier choices."""
    TERTIARY = 'TERTIARY', _('Tertiary')
    SECONDARY = 'SECONDARY', _('Secondary')
    PRIMARY = 'PRIMARY', _('Primary')


class VettingStatus(models.TextChoices):
    """Vetting status choices for approval workflow."""
    PENDING = 'PENDING', _('Pending')
    APPROVED = 'APPROVED', _('Approved')
    REJECTED = 'REJECTED', _('Rejected')
    INCOMPLETE = 'INCOMPLETE', _('Incomplete')


class NotificationType(models.TextChoices):
    """Notification type choices."""
    VETTING = 'VETTING', _('Vetting')
    BOOKING = 'BOOKING', _('Booking')
    PAYMENT = 'PAYMENT', _('Payment')
    SYSTEM = 'SYSTEM', _('System')


class User(AbstractBaseUser, PermissionsMixin):
    """
    Custom User model for WorkersCorner.

    Supports multiple roles (Admin, Provider, Individual, Customer),
    classification tiers (Tertiary, Secondary, Primary), vetting workflow,
    geospatial location, and financial tracking.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text=_('Unique identifier for the user.')
    )
    email = models.EmailField(
        unique=True,
        db_index=True,
        help_text=_('Email address used for login.')
    )
    first_name = models.CharField(
        max_length=150,
        blank=True,
        help_text=_('First name of the user.')
    )
    last_name = models.CharField(
        max_length=150,
        blank=True,
        help_text=_('Last name of the user.')
    )
    phone = models.CharField(
        max_length=30,
        blank=True,
        help_text=_('Phone number with country code.')
    )
    password = models.CharField(
        max_length=128,
        help_text=_('Hashed password.')
    )

    # Role and classification
    role = models.CharField(
        max_length=20,
        choices=UserRole.choices,
        default=UserRole.CUSTOMER,
        db_index=True,
        help_text=_('User role in the marketplace.')
    )
    classification = models.CharField(
        max_length=20,
        choices=Classification.choices,
        blank=True,
        null=True,
        db_index=True,
        help_text=_('Business classification tier (Tertiary/Secondary/Primary).')
    )
    vetting_status = models.CharField(
        max_length=20,
        choices=VettingStatus.choices,
        default=VettingStatus.INCOMPLETE,
        db_index=True,
        help_text=_('Current vetting status in approval workflow.')
    )
    provider_id = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='linked_individuals',
        limit_choices_to={'role': UserRole.PROVIDER},
        help_text=_('Provider that this individual belongs to (for PRIMARY classification).')
    )

    # Financial tracking
    outstanding_balance = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text=_('Outstanding balance due (e.g., cancellation fees).')
    )

    # Profile information
    location = gis_models.PointField(
        blank=True,
        null=True,
        srid=4326,
        geography=True,
        help_text=_('Geographic location (longitude, latitude).')
    )
    bio = models.TextField(
        blank=True,
        help_text=_('User biography or business description.')
    )
    address = models.TextField(
        blank=True,
        help_text=_('Physical address.')
    )
    profile_image = models.ImageField(
        upload_to='profiles/%Y/%m/',
        blank=True,
        null=True,
        help_text=_('Profile image or logo.')
    )
    identity_document_url = models.CharField(
        max_length=500,
        blank=True,
        null=True,
        help_text=_('S3 key to uploaded identity document (pre-signed URL generated on demand).')
    )
    certification_urls = models.JSONField(
        default=list,
        blank=True,
        help_text=_('List of S3 keys for certification documents.')
    )
    profile_complete = models.BooleanField(
        default=False,
        help_text=_('Whether the profile has been completed.')
    )

    # Django admin fields
    is_staff = models.BooleanField(
        default=False,
        help_text=_('Designates whether the user can log into the admin site.')
    )
    is_active = models.BooleanField(
        default=True,
        help_text=_('Designates whether this user should be treated as active.')
    )

    # Push notification token
    fcm_token = models.CharField(
        max_length=500,
        blank=True,
        null=True,
        db_index=True,
        help_text=_('Firebase Cloud Messaging registration token for push notifications.')
    )

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['first_name', 'last_name']

    class Meta:
        db_table = 'users'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['role', 'vetting_status']),
            models.Index(fields=['classification', 'vetting_status']),
            models.Index(fields=['provider_id', 'vetting_status']),
            models.Index(fields=['outstanding_balance']),
        ]
        verbose_name = _('user')
        verbose_name_plural = _('users')

    def __str__(self) -> str:
        return f'{self.email} ({self.role})'

    @property
    def full_name(self) -> str:
        """Return the user's full name."""
        return f'{self.first_name} {self.last_name}'.strip() or self.email

    @property
    def is_admin(self) -> bool:
        """Check if user is an admin."""
        return self.role == UserRole.ADMIN

    @property
    def is_provider(self) -> bool:
        """Check if user is a provider."""
        return self.role == UserRole.PROVIDER

    @property
    def is_individual(self) -> bool:
        """Check if user is an individual."""
        return self.role == UserRole.INDIVIDUAL

    @property
    def is_customer(self) -> bool:
        """Check if user is a customer."""
        return self.role == UserRole.CUSTOMER

    @property
    def can_provide_services(self) -> bool:
        """Check if user can create/offer services."""
        return self.role in (UserRole.PROVIDER, UserRole.INDIVIDUAL) and \
               self.vetting_status == VettingStatus.APPROVED

    def clean(self) -> None:
        """Validate model constraints."""
        from django.core.exceptions import ValidationError

        # Rule: If classification is PRIMARY, role must be INDIVIDUAL
        if self.classification == Classification.PRIMARY and self.role != UserRole.INDIVIDUAL:
            raise ValidationError({
                'role': _('Classification PRIMARY requires role INDIVIDUAL.')
            })

        # Rule: If classification is TERTIARY or SECONDARY, role must be PROVIDER
        if self.classification in (Classification.TERTIARY, Classification.SECONDARY) and \
           self.role != UserRole.PROVIDER:
            raise ValidationError({
                'role': _('Classification TERTIARY/SECONDARY requires role PROVIDER.')
            })

        # Rule: Individual must be linked to a provider
        if self.classification == Classification.PRIMARY and self.provider_id is None:
            raise ValidationError({
                'provider_id': _('PRIMARY classification requires a linked provider.')
            })

        super().clean()

    def save(self, *args, **kwargs) -> None:
        """Override save to ensure validation runs."""
        self.full_clean()
        super().save(*args, **kwargs)


class Notification(models.Model):
    """
    Notification model for user alerts.

    Tracks system notifications for vetting decisions, booking updates,
    payment events, and general system announcements.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text=_('Unique identifier for the notification.')
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='notifications',
        help_text=_('Recipient user.')
    )
    title = models.CharField(
        max_length=200,
        help_text=_('Notification title.')
    )
    message = models.TextField(
        help_text=_('Notification message body.')
    )
    notification_type = models.CharField(
        max_length=20,
        choices=NotificationType.choices,
        default=NotificationType.SYSTEM,
        db_index=True,
        help_text=_('Category of notification.')
    )
    is_read = models.BooleanField(
        default=False,
        db_index=True,
        help_text=_('Whether the notification has been read.')
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'notifications'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'is_read']),
            models.Index(fields=['notification_type']),
            models.Index(fields=['created_at']),
        ]
        verbose_name = _('notification')
        verbose_name_plural = _('notifications')

    def __str__(self) -> str:
        return f'Notification for {self.user.email}: {self.title}'

    def mark_as_read(self) -> None:
        """Mark notification as read."""
        if not self.is_read:
            self.is_read = True
            self.save(update_fields=['is_read'])

    @classmethod
    def create_notification(cls, user: User, title: str, message: str,
                           notification_type: str = NotificationType.SYSTEM) -> 'Notification':
        """
        Factory method to create a notification.

        Args:
            user: Recipient User instance.
            title: Notification title.
            message: Notification body.
            notification_type: Type from NotificationType choices.

        Returns:
            Created Notification instance.
        """
        return cls.objects.create(
            user=user,
            title=title,
            message=message,
            notification_type=notification_type
        )

    @classmethod
    def get_unread_count(cls, user: User) -> int:
        """Get unread notification count for a user."""
        return cls.objects.filter(user=user, is_read=False).count()
