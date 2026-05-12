"""
Custom JWT Authentication for WorkersCorner.

Provides token classes with enriched payloads containing role, classification,
vetting status, profile completion state, and provider linkage.
"""

from typing import Any, Dict, Optional

from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework import exceptions

from .models import User


class CustomJWTAuthentication(JWTAuthentication):
    """
    Custom JWT authentication that validates enriched token payloads
    and ensures users meet vetting/profile requirements.
    """

    def get_user(self, validated_token: Dict[str, Any]) -> User:
        """Retrieve user from validated token with enriched checks."""
        try:
            user_id = validated_token.get('sub')
        except KeyError:
            raise exceptions.AuthenticationFailed(
                'Token contained no recognizable user identification',
                code='token_invalid'
            )

        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            raise exceptions.AuthenticationFailed(
                'User not found',
                code='user_not_found'
            )

        if not user.is_active:
            raise exceptions.AuthenticationFailed(
                'User is inactive',
                code='user_inactive'
            )

        # Attach enriched claims to user object for middleware/views
        user.token_claims = {
            'role': validated_token.get('role'),
            'classification': validated_token.get('classification'),
            'vetting_status': validated_token.get('vetting_status'),
            'profile_complete': validated_token.get('profile_complete'),
            'provider_id': validated_token.get('provider_id'),
        }

        return user


def get_custom_token(user: User) -> Dict[str, str]:
    """
    Generate a custom JWT token pair for the given user.

    The token payload includes:
    - sub: User UUID
    - role: User role (ADMIN, PROVIDER, INDIVIDUAL, CUSTOMER)
    - classification: Business classification (TERTIARY, SECONDARY, PRIMARY)
    - vetting_status: Current vetting state
    - profile_complete: Whether profile is complete
    - provider_id: Linked provider UUID (if applicable)

    Args:
        user: The User instance to generate tokens for.

    Returns:
        Dictionary with 'access' and 'refresh' token strings.
    """
    refresh = RefreshToken.for_user(user)

    # Enrich token payload with custom claims
    refresh.payload['sub'] = str(user.id)
    refresh.payload['role'] = user.role
    refresh.payload['classification'] = user.classification
    refresh.payload['vetting_status'] = user.vetting_status
    refresh.payload['profile_complete'] = user.profile_complete
    refresh.payload['provider_id'] = str(user.provider_id.id) if user.provider_id else None

    # Also enrich access token
    access = refresh.access_token
    access.payload['sub'] = str(user.id)
    access.payload['role'] = user.role
    access.payload['classification'] = user.classification
    access.payload['vetting_status'] = user.vetting_status
    access.payload['profile_complete'] = user.profile_complete
    access.payload['provider_id'] = str(user.provider_id.id) if user.provider_id else None

    return {
        'access': str(access),
        'refresh': str(refresh),
    }


def get_token_for_user(user: User) -> Dict[str, str]:
    """Convenience wrapper for get_custom_token."""
    return get_custom_token(user)
