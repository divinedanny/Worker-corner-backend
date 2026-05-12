"""
Vetting Services for WorkersCorner.

Business logic for approval/rejection workflows, including provider vetting
by admins and individual vetting by providers. Handles state transitions,
notification creation, and validation.
"""

import logging
from typing import Optional

from django.db import transaction
from django.utils import timezone

from apps.users.models import (
    Classification,
    Notification,
    NotificationType,
    User,
    UserRole,
    VettingStatus,
)

from .models import (
    RelocationRequest,
    RelocationStatus,
    VettingDecision,
    VettingRecord,
    VettingReviewerRole,
    VettingSubjectRole,
)

logger = logging.getLogger(__name__)


class VettingServiceError(Exception):
    """Base exception for vetting service errors."""
    pass


class PermissionDenied(VettingServiceError):
    """Raised when user lacks permission for an action."""
    pass


class InvalidTransition(VettingServiceError):
    """Raised when a state transition is not allowed."""
    pass


class ResourceNotFound(VettingServiceError):
    """Raised when a target resource is not found."""
    pass


def approve_provider(admin_user: User, provider_id: str) -> VettingRecord:
    """
    Approve a provider by an admin.

    Args:
        admin_user: The admin user making the approval.
        provider_id: UUID of the provider to approve.

    Returns:
        The created VettingRecord.

    Raises:
        PermissionDenied: If the acting user is not an admin.
        ResourceNotFound: If the provider doesn't exist.
        InvalidTransition: If the provider cannot be approved.
    """
    if admin_user.role != UserRole.ADMIN:
        raise PermissionDenied('Only admins can approve providers.')

    try:
        provider = User.objects.get(
            id=provider_id,
            role=UserRole.PROVIDER,
            classification__in=(Classification.SECONDARY, Classification.TERTIARY)
        )
    except User.DoesNotExist:
        raise ResourceNotFound(f'Provider {provider_id} not found or is not a valid provider.')

    if provider.vetting_status == VettingStatus.APPROVED:
        raise InvalidTransition('Provider is already approved.')

    with transaction.atomic():
        # Update provider status
        provider.vetting_status = VettingStatus.APPROVED
        provider.save(update_fields=['vetting_status', 'updated_at'])

        # Create vetting record
        record = VettingRecord.objects.create(
            subject_user=provider,
            reviewer_user=admin_user,
            subject_role=VettingSubjectRole.PROVIDER,
            reviewer_role=VettingReviewerRole.ADMIN,
            decision=VettingDecision.APPROVED,
            reviewed_at=timezone.now(),
            documents_reviewed=_collect_document_keys(provider),
        )

        # Create notification
        Notification.create_notification(
            user=provider,
            title='Provider Application Approved',
            message='Congratulations! Your provider application has been approved. '
                    'You can now create services and accept bookings.',
            notification_type=NotificationType.VETTING,
        )

        logger.info(f"Provider {provider_id} approved by admin {admin_user.id}")
        return record


def reject_provider(admin_user: User, provider_id: str, reason: str = '') -> VettingRecord:
    """
    Reject a provider by an admin.

    Args:
        admin_user: The admin user making the rejection.
        provider_id: UUID of the provider to reject.
        reason: Rejection reason (required for rejection).

    Returns:
        The created VettingRecord.

    Raises:
        PermissionDenied: If the acting user is not an admin.
        ResourceNotFound: If the provider doesn't exist.
        InvalidTransition: If the provider is already approved.
        ValueError: If reason is not provided for rejection.
    """
    if admin_user.role != UserRole.ADMIN:
        raise PermissionDenied('Only admins can reject providers.')

    if not reason or not reason.strip():
        raise ValueError('A rejection reason is required.')

    try:
        provider = User.objects.get(
            id=provider_id,
            role=UserRole.PROVIDER,
            classification__in=(Classification.SECONDARY, Classification.TERTIARY)
        )
    except User.DoesNotExist:
        raise ResourceNotFound(f'Provider {provider_id} not found or is not a valid provider.')

    if provider.vetting_status == VettingStatus.APPROVED:
        raise InvalidTransition('Cannot reject an already approved provider.')

    with transaction.atomic():
        # Update provider status
        provider.vetting_status = VettingStatus.REJECTED
        provider.save(update_fields=['vetting_status', 'updated_at'])

        # Create vetting record
        record = VettingRecord.objects.create(
            subject_user=provider,
            reviewer_user=admin_user,
            subject_role=VettingSubjectRole.PROVIDER,
            reviewer_role=VettingReviewerRole.ADMIN,
            decision=VettingDecision.REJECTED,
            reason=reason,
            reviewed_at=timezone.now(),
            documents_reviewed=_collect_document_keys(provider),
        )

        # Create notification
        Notification.create_notification(
            user=provider,
            title='Provider Application Rejected',
            message=f'Your provider application has been rejected. Reason: {reason}. '
                    f'You can update your information and reapply.',
            notification_type=NotificationType.VETTING,
        )

        logger.info(f"Provider {provider_id} rejected by admin {admin_user.id}: {reason}")
        return record


def approve_individual(provider_user: User, individual_id: str) -> VettingRecord:
    """
    Approve an individual by their assigned provider.

    Args:
        provider_user: The provider user making the approval.
        individual_id: UUID of the individual to approve.

    Returns:
        The created VettingRecord.

    Raises:
        PermissionDenied: If the acting user is not a provider.
        ResourceNotFound: If the individual doesn't exist.
        PermissionDenied: If the individual is not assigned to this provider.
        InvalidTransition: If the individual is already approved.
    """
    if provider_user.role != UserRole.PROVIDER:
        raise PermissionDenied('Only providers can approve individuals.')

    try:
        individual = User.objects.get(
            id=individual_id,
            role=UserRole.INDIVIDUAL,
            classification=Classification.PRIMARY
        )
    except User.DoesNotExist:
        raise ResourceNotFound(f'Individual {individual_id} not found.')

    # Ensure the individual is linked to this provider
    if str(individual.provider_id_id) != str(provider_user.id):
        raise PermissionDenied('This individual is not assigned to you.')

    if individual.vetting_status == VettingStatus.APPROVED:
        raise InvalidTransition('Individual is already approved.')

    with transaction.atomic():
        # Update individual status
        individual.vetting_status = VettingStatus.APPROVED
        individual.save(update_fields=['vetting_status', 'updated_at'])

        # Create vetting record
        record = VettingRecord.objects.create(
            subject_user=individual,
            reviewer_user=provider_user,
            subject_role=VettingSubjectRole.INDIVIDUAL,
            reviewer_role=VettingReviewerRole.PROVIDER,
            decision=VettingDecision.APPROVED,
            reviewed_at=timezone.now(),
            documents_reviewed=_collect_document_keys(individual),
        )

        # Create notification
        Notification.create_notification(
            user=individual,
            title='Account Approved by Provider',
            message=f'Congratulations! Your account has been approved by {provider_user.full_name}. '
                    f'You can now provide services and accept bookings.',
            notification_type=NotificationType.VETTING,
        )

        logger.info(f"Individual {individual_id} approved by provider {provider_user.id}")
        return record


def reject_individual(provider_user: User, individual_id: str, reason: str = '') -> VettingRecord:
    """
    Reject an individual by their assigned provider.

    Args:
        provider_user: The provider user making the rejection.
        individual_id: UUID of the individual to reject.
        reason: Rejection reason (required for rejection).

    Returns:
        The created VettingRecord.

    Raises:
        PermissionDenied: If the acting user is not a provider.
        ResourceNotFound: If the individual doesn't exist.
        PermissionDenied: If the individual is not assigned to this provider.
        ValueError: If reason is not provided for rejection.
    """
    if provider_user.role != UserRole.PROVIDER:
        raise PermissionDenied('Only providers can reject individuals.')

    if not reason or not reason.strip():
        raise ValueError('A rejection reason is required.')

    try:
        individual = User.objects.get(
            id=individual_id,
            role=UserRole.INDIVIDUAL,
            classification=Classification.PRIMARY
        )
    except User.DoesNotExist:
        raise ResourceNotFound(f'Individual {individual_id} not found.')

    # Ensure the individual is linked to this provider
    if str(individual.provider_id_id) != str(provider_user.id):
        raise PermissionDenied('This individual is not assigned to you.')

    with transaction.atomic():
        # Update individual status to REJECTED
        individual.vetting_status = VettingStatus.REJECTED
        # Don't clear provider_id yet - they need to find a new provider first
        individual.save(update_fields=['vetting_status', 'updated_at'])

        # Create vetting record
        record = VettingRecord.objects.create(
            subject_user=individual,
            reviewer_user=provider_user,
            subject_role=VettingSubjectRole.INDIVIDUAL,
            reviewer_role=VettingReviewerRole.PROVIDER,
            decision=VettingDecision.REJECTED,
            reason=reason,
            reviewed_at=timezone.now(),
            documents_reviewed=_collect_document_keys(individual),
        )

        # Create notification
        Notification.create_notification(
            user=individual,
            title='Account Rejected by Provider',
            message=f'Your account has been rejected by {provider_user.full_name}. '
                    f'Reason: {reason}. You can find a new provider to apply to.',
            notification_type=NotificationType.VETTING,
        )

        logger.info(f"Individual {individual_id} rejected by provider {provider_user.id}: {reason}")
        return record


def request_relocation(
    individual: User,
    requested_provider_id: str,
    new_location_coords,
    proof_document=None,
) -> RelocationRequest:
    """
    Create a relocation request for an individual.

    Args:
        individual: The individual requesting relocation.
        requested_provider_id: UUID of the desired new provider.
        new_location_coords: Point object or (lat, lng) tuple.
        proof_document: Optional uploaded file for relocation proof.

    Returns:
        Created RelocationRequest.

    Raises:
        PermissionDenied: If user is not an individual.
        InvalidTransition: If individual has no current provider.
        ResourceNotFound: If requested provider doesn't exist.
        InvalidTransition: If there's already a pending relocation request.
    """
    if individual.role != UserRole.INDIVIDUAL:
        raise PermissionDenied('Only individuals can request relocation.')

    if not individual.provider_id:
        raise InvalidTransition('Individual must have a current provider to relocate.')

    try:
        requested_provider = User.objects.get(
            id=requested_provider_id,
            role=UserRole.PROVIDER,
            vetting_status=VettingStatus.APPROVED
        )
    except User.DoesNotExist:
        raise ResourceNotFound('Requested provider not found or not approved.')

    # Check if relocating to the same provider
    if str(individual.provider_id_id) == str(requested_provider_id):
        raise InvalidTransition('Cannot relocate to your current provider.')

    # Check for existing pending relocation
    existing = RelocationRequest.objects.filter(
        individual=individual,
        status=RelocationStatus.PENDING_ADMIN
    ).first()
    if existing:
        raise InvalidTransition('You already have a pending relocation request.')

    # Handle proof document upload if provided
    proof_s3_key = None
    if proof_document:
        from apps.users.upload_handlers import handle_relocation_proof_upload
        proof_s3_key = handle_relocation_proof_upload(individual, proof_document)

    # Create point from coordinates
    point = None
    if new_location_coords:
        from django.contrib.gis.geos import Point
        if isinstance(new_location_coords, (list, tuple)) and len(new_location_coords) >= 2:
            point = Point(new_location_coords[1], new_location_coords[0], srid=4326)  # lng, lat
        elif isinstance(new_location_coords, dict):
            point = Point(new_location_coords['lng'], new_location_coords['lat'], srid=4326)
        elif isinstance(new_location_coords, Point):
            point = new_location_coords

    relocation = RelocationRequest.objects.create(
        individual=individual,
        requested_provider=requested_provider,
        current_provider=individual.provider_id,
        new_location_coords=point,
        proof_document_url=proof_s3_key,
        status=RelocationStatus.PENDING_ADMIN,
    )

    logger.info(
        f"Relocation request created: individual={individual.id}, "
        f"from={individual.provider_id_id}, to={requested_provider_id}"
    )
    return relocation


def approve_relocation(admin_user: User, relocation_id: str) -> RelocationRequest:
    """
    Approve a relocation request (admin only).

    Args:
        admin_user: Admin user approving the request.
        relocation_id: UUID of the relocation request.

    Returns:
        Updated RelocationRequest.

    Raises:
        PermissionDenied: If user is not an admin.
        ResourceNotFound: If relocation request doesn't exist.
    """
    if admin_user.role != UserRole.ADMIN:
        raise PermissionDenied('Only admins can approve relocations.')

    try:
        relocation = RelocationRequest.objects.get(
            id=relocation_id,
            status=RelocationStatus.PENDING_ADMIN
        )
    except RelocationRequest.DoesNotExist:
        raise ResourceNotFound('Pending relocation request not found.')

    with transaction.atomic():
        relocation.approve(admin_user)

        # Create notification for individual
        Notification.create_notification(
            user=relocation.individual,
            title='Relocation Request Approved',
            message=f'Your relocation request to {relocation.requested_provider.full_name} '
                    f'has been approved. Your new provider will review your profile.',
            notification_type=NotificationType.VETTING,
        )

        # Create notification for new provider
        Notification.create_notification(
            user=relocation.requested_provider,
            title='New Individual Assigned',
            message=f'{relocation.individual.full_name} has been relocated to your team. '
                    f'Please review their profile for approval.',
            notification_type=NotificationType.VETTING,
        )

    logger.info(f"Relocation {relocation_id} approved by admin {admin_user.id}")
    return relocation


def reject_relocation(admin_user: User, relocation_id: str, notes: str = '') -> RelocationRequest:
    """
    Reject a relocation request (admin only).

    Args:
        admin_user: Admin user rejecting the request.
        relocation_id: UUID of the relocation request.
        notes: Optional admin notes.

    Returns:
        Updated RelocationRequest.

    Raises:
        PermissionDenied: If user is not an admin.
        ResourceNotFound: If relocation request doesn't exist.
    """
    if admin_user.role != UserRole.ADMIN:
        raise PermissionDenied('Only admins can reject relocations.')

    try:
        relocation = RelocationRequest.objects.get(
            id=relocation_id,
            status=RelocationStatus.PENDING_ADMIN
        )
    except RelocationRequest.DoesNotExist:
        raise ResourceNotFound('Pending relocation request not found.')

    with transaction.atomic():
        relocation.reject(admin_user, notes)

        # Create notification for individual
        Notification.create_notification(
            user=relocation.individual,
            title='Relocation Request Rejected',
            message=f'Your relocation request to {relocation.requested_provider.full_name} '
                    f'has been rejected{f": {notes}" if notes else ". "}'
                    f'Please contact support for more information.',
            notification_type=NotificationType.VETTING,
        )

    logger.info(f"Relocation {relocation_id} rejected by admin {admin_user.id}: {notes}")
    return relocation


def _collect_document_keys(user: User) -> list:
    """
    Collect document S3 keys from a user for vetting records.

    Args:
        user: User to collect documents from.

    Returns:
        List of S3 keys for documents belonging to the user.
    """
    docs = []
    if user.identity_document_url:
        docs.append(user.identity_document_url)
    if user.certification_urls:
        docs.extend(user.certification_urls)
    return docs
