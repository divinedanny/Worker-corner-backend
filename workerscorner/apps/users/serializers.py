"""
Serializers for the Users app.

Handles user registration, login, profile management, document uploads,
profile completion validation, and notification serialization.
"""

import logging
from typing import Any, Dict

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from rest_framework import serializers

from .authentication import get_custom_token
from .models import Classification, Notification, User, UserRole, VettingStatus

logger = logging.getLogger(__name__)


class UserSerializer(serializers.ModelSerializer):
    """Serializer for reading user data."""

    class Meta:
        model = User
        fields = [
            'id', 'email', 'first_name', 'last_name', 'full_name',
            'phone', 'role', 'classification', 'vetting_status',
            'provider_id', 'outstanding_balance', 'location',
            'bio', 'address', 'profile_image', 'identity_document_url',
            'certification_urls', 'profile_complete',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'email', 'role', 'vetting_status', 'provider_id',
            'outstanding_balance', 'identity_document_url',
            'certification_urls', 'profile_complete',
            'created_at', 'updated_at',
        ]


class UserMeSerializer(serializers.ModelSerializer):
    """
    Serializer for the current user's full profile.

    Includes pre-signed document URLs, provider details, outstanding balance,
    vetting status, and profile completion status.
    """

    provider_name = serializers.SerializerMethodField()
    linked_individuals_count = serializers.SerializerMethodField()
    identity_document_presigned_url = serializers.SerializerMethodField()
    certification_presigned_urls = serializers.SerializerMethodField()
    profile_completion_requirements = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'email', 'first_name', 'last_name', 'full_name',
            'phone', 'role', 'classification', 'vetting_status',
            'provider_id', 'provider_name', 'outstanding_balance',
            'location', 'bio', 'address', 'profile_image',
            'identity_document_url', 'identity_document_presigned_url',
            'certification_urls', 'certification_presigned_urls',
            'profile_complete', 'linked_individuals_count',
            'profile_completion_requirements',
            'created_at', 'updated_at',
        ]
        read_only_fields = fields

    def get_provider_name(self, obj: User) -> str:
        """Return the linked provider's name."""
        if obj.provider_id:
            return obj.provider_id.full_name
        return ''

    def get_linked_individuals_count(self, obj: User) -> int:
        """Return count of linked individuals (for providers)."""
        if obj.role == UserRole.PROVIDER:
            return obj.linked_individuals.count()
        return 0

    def get_identity_document_presigned_url(self, obj: User) -> str:
        """Generate pre-signed URL for identity document."""
        from .upload_handlers import generate_presigned_url
        if obj.identity_document_url:
            return generate_presigned_url(obj.identity_document_url, expiration=900) or ''
        return ''

    def get_certification_presigned_urls(self, obj: User) -> list:
        """Generate pre-signed URLs for all certifications."""
        from .upload_handlers import generate_presigned_urls
        if obj.certification_urls:
            return generate_presigned_urls(obj.certification_urls, expiration=900)
        return []

    def get_profile_completion_requirements(self, obj: User) -> dict:
        """Return detailed profile completion requirements status."""
        requirements = {
            'bio': bool(obj.bio and obj.bio.strip()),
            'address': bool(obj.address and obj.address.strip()),
            'phone': bool(obj.phone and obj.phone.strip()),
            'identity_document': bool(obj.identity_document_url),
        }

        if obj.role == UserRole.PROVIDER:
            requirements['certifications'] = bool(
                obj.certification_urls and len(obj.certification_urls) > 0
            )

        requirements['all_met'] = all(requirements.values())
        return requirements


class UserProfileUpdateSerializer(serializers.ModelSerializer):
    """
    Serializer for updating user profile.

    Allows updating: bio, address, phone, profile_image.
    Cannot change: role, classification, provider_id (except through relocation).
    """

    class Meta:
        model = User
        fields = [
            'first_name', 'last_name', 'phone',
            'bio', 'address', 'profile_image',
        ]

    def validate(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Validate the update data."""
        errors = {}

        # Ensure required fields remain populated if being cleared
        user = self.instance
        if 'first_name' in data and not data['first_name']:
            errors['first_name'] = 'First name cannot be empty.'
        if 'last_name' in data and not data['last_name']:
            errors['last_name'] = 'Last name cannot be empty.'

        if errors:
            raise serializers.ValidationError(errors)

        return data


class RegisterSerializer(serializers.ModelSerializer):
    """
    Serializer for user registration.

    Enforces business rules:
    - If classification=PRIMARY, role is forced to INDIVIDUAL
    - If classification=TERTIARY/SECONDARY, role must be PROVIDER
    - password and confirm_password must match
    """

    confirm_password = serializers.CharField(write_only=True, min_length=8)
    provider_id = serializers.UUIDField(required=False, allow_null=True)

    class Meta:
        model = User
        fields = [
            'email', 'first_name', 'last_name', 'phone',
            'password', 'confirm_password',
            'role', 'classification', 'provider_id',
            'bio', 'address',
        ]
        extra_kwargs = {
            'password': {'write_only': True, 'min_length': 8},
            'bio': {'required': False, 'allow_blank': True},
            'address': {'required': False, 'allow_blank': True},
        }

    def validate(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Validate registration data with business rules."""
        # Password match check
        if data.get('password') != data.get('confirm_password'):
            raise serializers.ValidationError(
                {'confirm_password': 'Passwords do not match.'}
            )

        # Validate password strength
        try:
            validate_password(data['password'])
        except ValidationError as e:
            raise serializers.ValidationError({'password': list(e.messages)})

        classification = data.get('classification')
        role = data.get('role')

        if classification:
            # Rule: PRIMARY classification forces INDIVIDUAL role
            if classification == Classification.PRIMARY:
                data['role'] = UserRole.INDIVIDUAL
                logger.info("Role forced to INDIVIDUAL for PRIMARY classification")

                # PRIMARY requires a linked provider
                if not data.get('provider_id'):
                    raise serializers.ValidationError(
                        {'provider_id': 'PRIMARY classification requires a provider_id.'}
                    )

            # Rule: TERTIARY/SECONDARY requires PROVIDER role
            elif classification in (Classification.TERTIARY, Classification.SECONDARY):
                if role != UserRole.PROVIDER:
                    raise serializers.ValidationError(
                        {'role': 'TERTIARY or SECONDARY classification requires role PROVIDER.'}
                    )

            # If no classification and role is PROVIDER/INDIVIDUAL, that's invalid
            if classification is None and role in (UserRole.PROVIDER, UserRole.INDIVIDUAL):
                raise serializers.ValidationError(
                    {'classification': 'Classification is required for PROVIDER or INDIVIDUAL roles.'}
                )

        return data

    def create(self, validated_data: Dict[str, Any]) -> User:
        """Create a new user with proper role assignment."""
        validated_data.pop('confirm_password', None)
        provider_id = validated_data.pop('provider_id', None)

        # Resolve provider_id to actual user
        provider = None
        if provider_id:
            try:
                provider = User.objects.get(id=provider_id, role=UserRole.PROVIDER)
            except User.DoesNotExist:
                raise serializers.ValidationError(
                    {'provider_id': 'Provider not found.'}
                )

        user = User.objects.create_user(
            email=validated_data.pop('email'),
            password=validated_data.pop('password'),
            provider_id=provider,
            **validated_data
        )

        # Generate tokens
        tokens = get_custom_token(user)

        # Attach tokens to user instance for the view
        user.tokens = tokens

        return user


class LoginSerializer(serializers.Serializer):
    """Serializer for user login."""

    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Validate credentials and return user with tokens."""
        from django.contrib.auth import authenticate

        email = data.get('email')
        password = data.get('password')

        if not email or not password:
            raise serializers.ValidationError(
                'Email and password are required.'
            )

        # Use email for authentication
        user = authenticate(
            request=self.context.get('request'),
            username=email,
            password=password
        )

        if not user:
            raise serializers.ValidationError(
                'Invalid email or password.',
                code='invalid_credentials'
            )

        if not user.is_active:
            raise serializers.ValidationError(
                'This account has been deactivated.',
                code='account_inactive'
            )

        # Generate custom tokens
        tokens = get_custom_token(user)

        return {
            'user': user,
            'tokens': tokens,
        }


class ProfileCompleteSerializer(serializers.ModelSerializer):
    """
    Serializer for completing user profile with documents.

    Handles multipart form data including document uploads.
    Sets vetting_status to PENDING upon completion.
    Validates all required fields are present for vetting submission.
    """

    identity_document = serializers.FileField(
        required=False,
        allow_null=True,
        validators=[FileExtensionValidator(allowed_extensions=['pdf', 'jpg', 'jpeg', 'png'])],
        help_text='Identity document (PDF, JPG, PNG, max 10MB)'
    )
    certifications = serializers.ListField(
        child=serializers.FileField(
            validators=[FileExtensionValidator(allowed_extensions=['pdf', 'jpg', 'jpeg', 'png'])]
        ),
        required=False,
        allow_empty=True,
        help_text='List of certification documents (PDF, JPG, PNG, each max 5MB)'
    )

    class Meta:
        model = User
        fields = [
            'first_name', 'last_name', 'phone',
            'bio', 'address', 'location',
            'profile_image',
            'identity_document', 'certifications',
        ]

    def validate(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Validate required fields for profile completion."""
        user = self.instance

        # Merge with existing data for validation
        first_name = data.get('first_name', user.first_name)
        last_name = data.get('last_name', user.last_name)
        phone = data.get('phone', user.phone)
        bio = data.get('bio', user.bio)
        address = data.get('address', user.address)

        errors = {}
        if not first_name or not first_name.strip():
            errors['first_name'] = 'First name is required.'
        if not last_name or not last_name.strip():
            errors['last_name'] = 'Last name is required.'
        if not phone or not phone.strip():
            errors['phone'] = 'Phone number is required.'
        if not bio or not bio.strip():
            errors['bio'] = 'Bio is required for profile completion.'
        if not address or not address.strip():
            errors['address'] = 'Address is required for profile completion.'

        # For providers/individuals, identity document is required
        if user.role in (UserRole.PROVIDER, UserRole.INDIVIDUAL):
            identity_doc = data.get('identity_document')
            existing_doc = user.identity_document_url
            if not identity_doc and not existing_doc:
                errors['identity_document'] = 'Identity document is required for providers/individuals.'

        # For providers, at least one certification is required
        if user.role == UserRole.PROVIDER:
            certs = data.get('certifications', [])
            existing_certs = user.certification_urls
            if (not certs or len(certs) == 0) and (not existing_certs or len(existing_certs) == 0):
                errors['certifications'] = 'At least one certification is required for providers.'

        if errors:
            raise serializers.ValidationError(errors)

        return data

    def update(self, instance: User, validated_data: Dict[str, Any]) -> User:
        """Update profile and handle document uploads."""
        from .upload_handlers import (
            handle_certifications_upload,
            handle_identity_document_upload,
        )

        identity_doc = validated_data.pop('identity_document', None)
        certifications = validated_data.pop('certifications', [])

        # Update basic fields
        for field in ['first_name', 'last_name', 'phone', 'bio', 'address', 'location', 'profile_image']:
            if field in validated_data:
                setattr(instance, field, validated_data[field])

        # Upload identity document if provided
        if identity_doc:
            try:
                handle_identity_document_upload(instance, identity_doc)
                logger.info(f"Identity document uploaded for user {instance.id}")
            except Exception as e:
                logger.error(f"Failed to upload identity document: {e}")
                raise serializers.ValidationError(
                    {'identity_document': f'Upload failed: {str(e)}'}
                )

        # Upload certifications if provided
        if certifications:
            try:
                handle_certifications_upload(instance, certifications)
            except Exception as e:
                logger.error(f"Failed to upload certifications: {e}")
                raise serializers.ValidationError(
                    {'certifications': f'Upload failed: {str(e)}'}
                )

        # Mark profile as complete and set vetting to PENDING
        instance.profile_complete = True
        if instance.role in (UserRole.PROVIDER, UserRole.INDIVIDUAL):
            instance.vetting_status = VettingStatus.PENDING

        instance.save()
        return instance


class ProfileCompletionSerializer(serializers.Serializer):
    """
    Standalone serializer for validating profile completion requirements.

    Returns detailed validation of what is missing for profile completion.
    Does not modify the user instance.
    """

    user_id = serializers.UUIDField(read_only=True)
    role = serializers.CharField(read_only=True)
    profile_complete = serializers.BooleanField(read_only=True)
    vetting_status = serializers.CharField(read_only=True)

    # Required fields validation
    bio = serializers.BooleanField(read_only=True)
    address = serializers.BooleanField(read_only=True)
    phone = serializers.BooleanField(read_only=True)
    identity_document = serializers.BooleanField(read_only=True)
    certifications = serializers.BooleanField(read_only=True)

    all_requirements_met = serializers.BooleanField(read_only=True)
    missing_fields = serializers.ListField(child=serializers.CharField(), read_only=True)

    def validate(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Validate that user meets all profile completion requirements."""
        user = self.context.get('user')
        if not user:
            raise serializers.ValidationError('User context is required.')

        missing = []

        has_bio = bool(user.bio and user.bio.strip())
        has_address = bool(user.address and user.address.strip())
        has_phone = bool(user.phone and user.phone.strip())
        has_identity = bool(user.identity_document_url)

        if not has_bio:
            missing.append('bio')
        if not has_address:
            missing.append('address')
        if not has_phone:
            missing.append('phone')
        if not has_identity:
            missing.append('identity_document')

        # Role-specific requirements
        has_certifications = True  # Default True for non-providers
        if user.role == UserRole.PROVIDER:
            has_certifications = bool(
                user.certification_urls and len(user.certification_urls) > 0
            )
            if not has_certifications:
                missing.append('certifications')

        all_met = (
            has_bio and has_address and has_phone and
            has_identity and has_certifications
        )

        return {
            'user_id': user.id,
            'role': user.role,
            'profile_complete': user.profile_complete,
            'vetting_status': user.vetting_status,
            'bio': has_bio,
            'address': has_address,
            'phone': has_phone,
            'identity_document': has_identity,
            'certifications': has_certifications,
            'all_requirements_met': all_met,
            'missing_fields': missing,
        }


class ProfileDocumentSerializer(serializers.Serializer):
    """Serializer for uploading additional profile documents."""

    document = serializers.FileField(
        validators=[FileExtensionValidator(allowed_extensions=['pdf', 'jpg', 'jpeg', 'png'])]
    )
    document_type = serializers.ChoiceField(
        choices=[('identity', 'Identity'), ('certification', 'Certification')]
    )


class ProviderListSerializer(serializers.ModelSerializer):
    """
    Serializer for listing available providers.

    Includes provider name, classification, and industry types they cover.
    """

    industry_types = serializers.SerializerMethodField()
    individual_count = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'email', 'first_name', 'last_name', 'full_name',
            'phone', 'classification', 'bio', 'address',
            'location', 'profile_image', 'industry_types',
            'individual_count', 'created_at',
        ]
        read_only_fields = fields

    def get_industry_types(self, obj: User) -> list:
        """Return list of unique industry types from the provider's services."""
        from apps.services.models import Service
        try:
            taxonomy_ids = Service.objects.filter(
                owner=obj,
                is_active=True
            ).values_list('taxonomy_id', flat=True).distinct()

            from apps.taxonomy.models import Taxonomy
            industries = Taxonomy.objects.filter(
                id__in=list(taxonomy_ids)
            ).values_list('industry_type', flat=True).distinct()

            return list(industries)
        except Exception:
            return []

    def get_individual_count(self, obj: User) -> int:
        """Return count of linked individuals."""
        return obj.linked_individuals.filter(
            vetting_status=VettingStatus.APPROVED
        ).count()


class SelectProviderSerializer(serializers.Serializer):
    """Serializer for selecting a new provider (for rejected individuals)."""

    provider_id = serializers.UUIDField(required=True)

    def validate_provider_id(self, value):
        """Validate that the selected provider exists and is approved."""
        try:
            provider = User.objects.get(
                id=value,
                role=UserRole.PROVIDER,
                vetting_status=VettingStatus.APPROVED
            )
        except User.DoesNotExist:
            raise serializers.ValidationError('Provider not found or not approved.')
        return value


class NotificationSerializer(serializers.ModelSerializer):
    """Serializer for notifications."""

    class Meta:
        model = Notification
        fields = [
            'id', 'title', 'message', 'notification_type',
            'is_read', 'created_at',
        ]
        read_only_fields = fields


class ForgotPasswordSerializer(serializers.Serializer):
    """Serializer for forgot password request."""

    email = serializers.EmailField()


class ResetPasswordSerializer(serializers.Serializer):
    """Serializer for password reset with token."""

    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, min_length=8)
    confirm_password = serializers.CharField(write_only=True, min_length=8)

    def validate(self, data: Dict[str, Any]) -> Dict[str, Any]:
        if data['new_password'] != data['confirm_password']:
            raise serializers.ValidationError(
                {'confirm_password': 'Passwords do not match.'}
            )
        try:
            validate_password(data['new_password'])
        except ValidationError as e:
            raise serializers.ValidationError(
                {'new_password': list(e.messages)}
            )
        return data


class RelocationRequestCreateSerializer(serializers.Serializer):
    """Serializer for creating a relocation request."""

    requested_provider_id = serializers.UUIDField(required=True)
    new_location_coords = serializers.DictField(required=True)
    proof_document = serializers.FileField(required=False)

    def validate_requested_provider_id(self, value):
        """Validate requested provider exists and is approved."""
        try:
            provider = User.objects.get(
                id=value,
                role=UserRole.PROVIDER,
                vetting_status=VettingStatus.APPROVED
            )
        except User.DoesNotExist:
            raise serializers.ValidationError('Requested provider not found or not approved.')
        return value

    def validate_new_location_coords(self, value):
        """Validate coordinates contain lat and lng."""
        if 'lat' not in value or 'lng' not in value:
            raise serializers.ValidationError('Coordinates must include lat and lng.')
        try:
            float(value['lat'])
            float(value['lng'])
        except (ValueError, TypeError):
            raise serializers.ValidationError('Invalid coordinate values.')
        return value
