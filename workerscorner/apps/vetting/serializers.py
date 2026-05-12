"""
Serializers for the Vetting app.

Handles vetting decisions, vetting records, and relocation requests
with validation for role-based access.
"""

from rest_framework import serializers

from .models import RelocationRequest, VettingDecision, VettingRecord


class VettingDecisionSerializer(serializers.Serializer):
    """Serializer for making a vetting decision."""

    decision = serializers.ChoiceField(choices=[VettingDecision.APPROVED, VettingDecision.REJECTED])
    reason = serializers.CharField(required=False, allow_blank=True)

    def validate(self, data):
        """Validate that reason is provided for rejections."""
        if data.get('decision') == VettingDecision.REJECTED:
            reason = data.get('reason', '')
            if not reason or not reason.strip():
                raise serializers.ValidationError(
                    {'reason': 'A reason is required for rejections.'}
                )
        return data


class VettingRecordSerializer(serializers.ModelSerializer):
    """Serializer for reading vetting records."""

    subject_name = serializers.CharField(source='subject_user.full_name', read_only=True)
    subject_email = serializers.CharField(source='subject_user.email', read_only=True)
    reviewer_name = serializers.CharField(source='reviewer_user.full_name', read_only=True)

    class Meta:
        model = VettingRecord
        fields = [
            'id', 'subject_user', 'subject_name', 'subject_email',
            'reviewer_user', 'reviewer_name',
            'subject_role', 'reviewer_role',
            'decision', 'reason', 'reviewed_at',
            'documents_reviewed',
            'created_at', 'updated_at',
        ]


class ProviderPendingSerializer(serializers.Serializer):
    """
    Serializer for pending provider listings (admin view).

    Includes user details and pre-signed document URLs.
    """

    id = serializers.UUIDField(read_only=True)
    email = serializers.EmailField(read_only=True)
    full_name = serializers.CharField(read_only=True)
    phone = serializers.CharField(read_only=True)
    classification = serializers.CharField(read_only=True)
    bio = serializers.CharField(read_only=True)
    address = serializers.CharField(read_only=True)
    identity_document_url = serializers.CharField(read_only=True)
    certification_urls = serializers.ListField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class IndividualPendingSerializer(serializers.Serializer):
    """
    Serializer for pending individual listings (provider view).

    Includes user details and pre-signed document URLs.
    """

    id = serializers.UUIDField(read_only=True)
    email = serializers.EmailField(read_only=True)
    full_name = serializers.CharField(read_only=True)
    phone = serializers.CharField(read_only=True)
    classification = serializers.CharField(read_only=True)
    bio = serializers.CharField(read_only=True)
    identity_document_url = serializers.CharField(read_only=True)
    certification_urls = serializers.ListField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class RelocationRequestSerializer(serializers.ModelSerializer):
    """Serializer for relocation requests."""

    individual_name = serializers.CharField(source='individual.full_name', read_only=True)
    individual_email = serializers.CharField(source='individual.email', read_only=True)
    current_provider_name = serializers.CharField(source='current_provider.full_name', read_only=True)
    requested_provider_name = serializers.CharField(source='requested_provider.full_name', read_only=True)
    proof_document_presigned_url = serializers.SerializerMethodField()

    class Meta:
        model = RelocationRequest
        fields = [
            'id', 'individual', 'individual_name', 'individual_email',
            'current_provider', 'current_provider_name',
            'requested_provider', 'requested_provider_name',
            'new_location_coords', 'proof_document_url',
            'proof_document_presigned_url',
            'status', 'admin_notes',
            'requested_at', 'resolved_at',
        ]
        read_only_fields = [
            'id', 'individual', 'current_provider', 'requested_provider',
            'status', 'requested_at', 'resolved_at',
        ]

    def get_proof_document_presigned_url(self, obj):
        """Generate pre-signed URL for the proof document."""
        from apps.users.upload_handlers import generate_presigned_url
        if obj.proof_document_url:
            return generate_presigned_url(obj.proof_document_url, expiration=900)
        return None


class RelocationDecisionSerializer(serializers.Serializer):
    """Serializer for admin relocation decision."""

    decision = serializers.ChoiceField(choices=['APPROVED', 'REJECTED'])
    admin_notes = serializers.CharField(required=False, allow_blank=True)

    def validate(self, data):
        """Validate the decision value."""
        from .models import RelocationStatus
        decision = data.get('decision')
        if decision not in [RelocationStatus.APPROVED, RelocationStatus.REJECTED]:
            raise serializers.ValidationError(
                {'decision': f'Invalid decision. Must be APPROVED or REJECTED.'}
            )
        return data
