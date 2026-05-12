"""
Provider Meeting models and services for WorkersCorner.

Supports admin-scheduled meetings with provider segmentation,
attendance tracking, and automated notifications.
"""

import uuid
import logging

from django.db import models, transaction
from django.utils import timezone

logger = logging.getLogger(__name__)


class ProviderMeeting(models.Model):
    """
    Admin-scheduled meeting for providers.

    Supports segmentation by classification tier and region,
with attendance tracking and calendar integration placeholders.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    title = models.CharField(
        max_length=255,
        help_text='Meeting title or subject.'
    )
    description = models.TextField(
        blank=True,
        help_text='Detailed meeting description or agenda.'
    )
    scheduled_at = models.DateTimeField(
        db_index=True,
        help_text='When the meeting is scheduled.'
    )
    duration_minutes = models.IntegerField(
        default=60,
        help_text='Expected meeting duration in minutes.'
    )
    meeting_link = models.URLField(
        max_length=500,
        blank=True,
        help_text='Zoom/Google Meet link for the meeting.'
    )
    host = models.ForeignKey(
        'users.User',
        on_delete=models.CASCADE,
        related_name='hosted_meetings',
        help_text='Admin who scheduled the meeting.'
    )

    # Segmentation choices
    SEGMENT_ALL = 'ALL'
    SEGMENT_PRIMARY = 'PRIMARY'
    SEGMENT_SECONDARY = 'SECONDARY'
    SEGMENT_TERTIARY = 'TERTIARY'
    SEGMENT_REGION_A = 'REGION_A'
    SEGMENT_REGION_B = 'REGION_B'

    SEGMENT_CHOICES = [
        (SEGMENT_ALL, 'All Providers'),
        (SEGMENT_PRIMARY, 'Primary Providers'),
        (SEGMENT_SECONDARY, 'Secondary Providers'),
        (SEGMENT_TERTIARY, 'Tertiary Providers'),
        (SEGMENT_REGION_A, 'Region A'),
        (SEGMENT_REGION_B, 'Region B'),
    ]
    segment = models.CharField(
        max_length=20,
        choices=SEGMENT_CHOICES,
        default=SEGMENT_ALL,
        db_index=True,
        help_text='Target provider segment for this meeting.'
    )

    created_at = models.DateTimeField(auto_now_add=True)
    is_cancelled = models.BooleanField(
        default=False,
        db_index=True,
        help_text='Whether the meeting has been cancelled.'
    )

    class Meta:
        db_table = 'provider_meetings'
        ordering = ['-scheduled_at']
        indexes = [
            models.Index(fields=['scheduled_at', 'is_cancelled']),
            models.Index(fields=['segment', 'is_cancelled']),
        ]

    def __str__(self):
        return f'{self.title} ({self.scheduled_at})'

    @property
    def is_upcoming(self):
        """Check if meeting is in the future and not cancelled."""
        return self.scheduled_at > timezone.now() and not self.is_cancelled

    @property
    def is_past(self):
        """Check if meeting has already occurred."""
        return self.scheduled_at <= timezone.now()

    @property
    def attendance_count(self):
        """Get count of providers who attended."""
        return self.attendances.filter(attended=True).count()

    @property
    def total_invited(self):
        """Get total count of invited providers."""
        return self.attendances.count()

    def get_target_providers(self):
        """
        Get providers who should attend this meeting.

        Filters by classification tier based on segment setting.
        All queries filter for APPROVED providers.
        """
        from .models import User, UserRole, VettingStatus

        queryset = User.objects.filter(
            role=UserRole.PROVIDER,
            vetting_status=VettingStatus.APPROVED
        )

        if self.segment == self.SEGMENT_PRIMARY:
            queryset = queryset.filter(classification='PRIMARY')
        elif self.segment == self.SEGMENT_SECONDARY:
            queryset = queryset.filter(classification='SECONDARY')
        elif self.segment == self.SEGMENT_TERTIARY:
            queryset = queryset.filter(classification='TERTIARY')
        # REGION_A and REGION_B would filter by geographic boundaries
        # using location__within for polygon regions (placeholder)

        return queryset

    def invite_providers(self):
        """
        Create attendance records for all target providers.
        Called after meeting creation.
        """
        providers = self.get_target_providers()
        attendance_records = [
            MeetingAttendance(meeting=self, provider=provider)
            for provider in providers
        ]
        with transaction.atomic():
            MeetingAttendance.objects.bulk_create(
                attendance_records,
                ignore_conflicts=True
            )
        logger.info(
            f"Meeting {self.id}: Invited {len(attendance_records)} providers "
            f"(segment={self.segment})"
        )
        return len(attendance_records)

    def cancel(self):
        """Cancel the meeting."""
        if not self.is_cancelled:
            self.is_cancelled = True
            self.save(update_fields=['is_cancelled'])
            logger.info(f"Meeting {self.id} cancelled")

    @classmethod
    def get_upcoming_for_provider(cls, provider):
        """Get upcoming meetings for a specific provider."""
        now = timezone.now()
        return cls.objects.filter(
            scheduled_at__gt=now,
            is_cancelled=False,
            attendances__provider=provider
        ).select_related('host').order_by('scheduled_at')

    @classmethod
    def get_all_upcoming(cls):
        """Get all upcoming meetings (admin view)."""
        now = timezone.now()
        return cls.objects.filter(
            scheduled_at__gt=now,
            is_cancelled=False
        ).select_related('host').order_by('scheduled_at')


class MeetingAttendance(models.Model):
    """
    Tracks a provider's attendance to a meeting.

    Records join/leave timestamps for attendance analytics.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    meeting = models.ForeignKey(
        ProviderMeeting,
        on_delete=models.CASCADE,
        related_name='attendances',
    )
    provider = models.ForeignKey(
        'users.User',
        on_delete=models.CASCADE,
        related_name='meeting_attendances',
    )
    attended = models.BooleanField(
        default=False,
        help_text='Whether the provider actually attended.'
    )
    joined_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When the provider joined the meeting.'
    )
    left_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When the provider left the meeting.'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'meeting_attendances'
        unique_together = [('meeting', 'provider')]
        indexes = [
            models.Index(fields=['meeting', 'attended']),
            models.Index(fields=['provider', 'meeting']),
        ]

    def __str__(self):
        return f'{self.provider.email} - {self.meeting.title}'

    def mark_attended(self):
        """Mark provider as having attended."""
        if not self.attended:
            self.attended = True
            self.joined_at = timezone.now()
            self.save(update_fields=['attended', 'joined_at'])

    def mark_left(self):
        """Record when provider left the meeting."""
        self.left_at = timezone.now()
        self.save(update_fields=['left_at'])
