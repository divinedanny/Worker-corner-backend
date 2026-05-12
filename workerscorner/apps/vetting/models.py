"""
Vetting models for WorkersCorner.

Tracks approval workflows: Admin -> Provider -> Individual,
and relocation requests for provider switching.
"""

import uuid

from django.contrib.gis.db import models as gis_models
from django.db import models
from django.utils.translation import gettext_lazy as _


class VettingDecision(models.TextChoices):
    """Vetting decision choices."""
    PENDING = 'PENDING', _('Pending')
    APPROVED = 'APPROVED', _('Approved')
    REJECTED = 'REJECTED', _('Rejected')


class VettingSubjectRole(models.TextChoices):
    """Role of the subject being vetted."""
    PROVIDER = 'PROVIDER', _('Provider')
    INDIVIDUAL = 'INDIVIDUAL', _('Individual')


class VettingReviewerRole(models.TextChoices):
    """Role of the reviewer conducting the vetting."""
    ADMIN = 'ADMIN', _('Admin')
    PROVIDER = 'PROVIDER', _('Provider')


class RelocationStatus(models.TextChoices):
    """Relocation request status choices."""
    PENDING_ADMIN = 'PENDING_ADMIN', _('Pending Admin Approval')
    APPROVED = 'APPROVED', _('Approved')
    REJECTED = 'REJECTED', _('Rejected')


class VettingRecord(models.Model):
    """
    Record of a vetting decision.

    Tracks who reviewed a user, their roles, the decision made,
    which documents were reviewed, and when.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    subject_user = models.ForeignKey(
        'users.User',
        on_delete=models.CASCADE,
        related_name='vetting_records',
        help_text=_('User being vetted.')
    )
    reviewer_user = models.ForeignKey(
        'users.User',
        on_delete=models.PROTECT,
        related_name='reviews_conducted',
        help_text=_('Admin or Provider who conducted the review.')
    )
    subject_role = models.CharField(
        max_length=20,
        choices=VettingSubjectRole.choices,
        help_text=_('Role of the subject at the time of vetting.')
    )
    reviewer_role = models.CharField(
        max_length=20,
        choices=VettingReviewerRole.choices,
        help_text=_('Role of the reviewer at the time of vetting.')
    )
    decision = models.CharField(
        max_length=20,
        choices=VettingDecision.choices,
        default=VettingDecision.PENDING,
        help_text=_('Vetting decision.')
    )
    reason = models.TextField(
        blank=True,
        help_text=_('Rejection reason or review notes.')
    )
    reviewed_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text=_('When the review was completed.')
    )
    documents_reviewed = models.JSONField(
        default=list,
        blank=True,
        help_text=_('List of document S3 keys that were reviewed.')
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'vetting_records'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['subject_user', 'decision']),
            models.Index(fields=['reviewer_user', 'subject_role']),
            models.Index(fields=['created_at']),
        ]
        verbose_name = _('vetting record')
        verbose_name_plural = _('vetting records')

    def __str__(self) -> str:
        return f'Vetting {self.subject_user.email} by {self.reviewer_user.email}: {self.decision}'

    def approve(self) -> None:
        """Mark the vetting record as approved."""
        from django.utils import timezone
        self.decision = VettingDecision.APPROVED
        self.reviewed_at = timezone.now()
        self.save(update_fields=['decision', 'reviewed_at', 'updated_at'])

    def reject(self, reason: str = '') -> None:
        """Mark the vetting record as rejected with a reason."""
        from django.utils import timezone
        self.decision = VettingDecision.REJECTED
        self.reason = reason
        self.reviewed_at = timezone.now()
        self.save(update_fields=['decision', 'reason', 'reviewed_at', 'updated_at'])


class RelocationRequest(models.Model):
    """
    Request for an Individual to relocate/switch providers.

    Requires admin approval to change provider_id linkage.
    Individual must provide proof document supporting the relocation.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    individual = models.ForeignKey(
        'users.User',
        on_delete=models.CASCADE,
        related_name='relocation_requests',
        limit_choices_to={'role': 'INDIVIDUAL'},
        help_text=_('Individual requesting relocation.')
    )
    requested_provider = models.ForeignKey(
        'users.User',
        on_delete=models.PROTECT,
        related_name='incoming_relocation_requests',
        limit_choices_to={'role': 'PROVIDER'},
        help_text=_('Requested new provider.')
    )
    current_provider = models.ForeignKey(
        'users.User',
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name='departing_individuals',
        limit_choices_to={'role': 'PROVIDER'},
        help_text=_('Current provider (null if none).')
    )
    new_location_coords = gis_models.PointField(
        blank=True,
        null=True,
        srid=4326,
        geography=True,
        help_text=_('New geographic location coordinates.')
    )
    proof_document_url = models.CharField(
        max_length=500,
        blank=True,
        null=True,
        help_text=_('S3 key to uploaded proof document for relocation.')
    )
    status = models.CharField(
        max_length=20,
        choices=RelocationStatus.choices,
        default=RelocationStatus.PENDING_ADMIN,
        help_text=_('Approval status of the relocation request.')
    )
    admin_notes = models.TextField(
        blank=True,
        help_text=_('Admin review notes.')
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text=_('When the request was resolved.')
    )

    class Meta:
        db_table = 'relocation_requests'
        ordering = ['-requested_at']
        indexes = [
            models.Index(fields=['individual', 'status']),
            models.Index(fields=['requested_provider', 'status']),
            models.Index(fields=['status', 'requested_at']),
        ]
        verbose_name = _('relocation request')
        verbose_name_plural = _('relocation requests')
        constraints = [
            models.UniqueConstraint(
                fields=['individual', 'status'],
                condition=models.Q(status='PENDING_ADMIN'),
                name='unique_pending_relocation_per_individual'
            ),
        ]

    def __str__(self) -> str:
        current = self.current_provider.email if self.current_provider else 'None'
        return f'Relocation {self.individual.email}: {current} -> {self.requested_provider.email}'

    def approve(self, admin_user) -> None:
        """Approve the relocation request and transfer the individual."""
        from django.utils import timezone
        from apps.users.models import VettingStatus

        with models.transaction.atomic():
            self.status = RelocationStatus.APPROVED
            self.resolved_at = timezone.now()
            self.save(update_fields=['status', 'resolved_at'])

            # Update individual's provider assignment
            individual = self.individual
            individual.provider_id = self.requested_provider
            individual.vetting_status = VettingStatus.PENDING
            individual.save(update_fields=['provider_id', 'vetting_status', 'updated_at'])

    def reject(self, admin_user, notes: str = '') -> None:
        """Reject the relocation request."""
        from django.utils import timezone
        self.status = RelocationStatus.REJECTED
        self.admin_notes = notes
        self.resolved_at = timezone.now()
        self.save(update_fields=['status', 'admin_notes', 'resolved_at'])
