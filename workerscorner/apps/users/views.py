"""
Views for the Users app.

Handles authentication (register, login, password reset),
profile management, document uploads, notifications,
provider selection, and relocation requests.
"""

import logging

from django.contrib.auth import authenticate
from django.core.exceptions import ValidationError
from django.db import transaction
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import generics, permissions, status, throttling
from rest_framework.decorators import api_view, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .ai_profiles import AIProfileService
from .authentication import get_custom_token
from .models import Classification, Notification, User, UserRole, VettingStatus
from .serializers import (
    ForgotPasswordSerializer,
    LoginSerializer,
    NotificationSerializer,
    ProfileCompleteSerializer,
    ProfileCompletionSerializer,
    ProfileDocumentSerializer,
    ProviderListSerializer,
    RegisterSerializer,
    RelocationRequestCreateSerializer,
    ResetPasswordSerializer,
    SelectProviderSerializer,
    UserMeSerializer,
    UserProfileUpdateSerializer,
)
from .upload_handlers import (
    generate_presigned_url,
    handle_certifications_upload,
    handle_identity_document_upload,
    handle_relocation_proof_upload,
)


class AIRateThrottle(throttling.BaseThrottle):
    """
    Custom rate throttle for AI endpoints.
    Allows 5 requests per hour per user.
    """

    def allow_request(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False

        from django.core.cache import cache
        cache_key = f'ai_rate_limit:{user.id}'
        current = cache.get(cache_key, 0)

        if current >= 5:
            return False

        if current == 0:
            cache.set(cache_key, 1, timeout=3600)
        else:
            cache.incr(cache_key)
        return True

    def wait(self):
        return 3600

logger = logging.getLogger(__name__)


class RegisterView(APIView):
    """
    POST /api/v1/auth/register/

    Register a new user.
    - If classification=PRIMARY, role is forced to INDIVIDUAL.
    - If classification=TERTIARY/SECONDARY, role must be PROVIDER.
    - Returns JWT token pair on success.
    """
    permission_classes = [permissions.AllowAny]
    parser_classes = [JSONParser, FormParser, MultiPartParser]

    @swagger_auto_schema(
        operation_description='Register a new user account.',
        request_body=RegisterSerializer,
        responses={
            201: openapi.Response('User registered successfully', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'user': openapi.Schema(type=openapi.TYPE_OBJECT),
                    'tokens': openapi.Schema(type=openapi.TYPE_OBJECT),
                }
            )),
            400: 'Validation error',
        }
    )
    def post(self, request: Request) -> Response:
        """Handle user registration."""
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        tokens = get_custom_token(user)

        return Response({
            'user': {
                'id': str(user.id),
                'email': user.email,
                'first_name': user.first_name,
                'last_name': user.last_name,
                'role': user.role,
                'classification': user.classification,
                'vetting_status': user.vetting_status,
                'provider_id': str(user.provider_id.id) if user.provider_id else None,
                'profile_complete': user.profile_complete,
            },
            'tokens': tokens,
        }, status=status.HTTP_201_CREATED)


class LoginView(APIView):
    """
    POST /api/v1/auth/login/

    Authenticate user and return JWT tokens with enriched payload.
    """
    permission_classes = [permissions.AllowAny]
    parser_classes = [JSONParser, FormParser]

    @swagger_auto_schema(
        operation_description='Authenticate and receive JWT tokens.',
        request_body=LoginSerializer,
        responses={
            200: openapi.Response('Login successful', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'user': openapi.Schema(type=openapi.TYPE_OBJECT),
                    'tokens': openapi.Schema(type=openapi.TYPE_OBJECT),
                }
            )),
            401: 'Invalid credentials',
        }
    )
    def post(self, request: Request) -> Response:
        """Handle user login."""
        serializer = LoginSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        result = serializer.validated_data
        user = result['user']
        tokens = result['tokens']

        return Response({
            'user': {
                'id': str(user.id),
                'email': user.email,
                'first_name': user.first_name,
                'last_name': user.last_name,
                'role': user.role,
                'classification': user.classification,
                'vetting_status': user.vetting_status,
                'profile_complete': user.profile_complete,
                'provider_id': str(user.provider_id.id) if user.provider_id else None,
            },
            'tokens': tokens,
        }, status=status.HTTP_200_OK)


class GetMeView(APIView):
    """
    GET /api/v1/users/me/

    Return the current authenticated user's full profile with
    pre-signed document URLs, provider details, outstanding balance,
    vetting status, and profile completion status.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Get current user profile with pre-signed document URLs.',
        responses={
            200: UserMeSerializer,
            401: 'Authentication required',
        }
    )
    def get(self, request: Request) -> Response:
        """Return current user profile."""
        serializer = UserMeSerializer(request.user)
        return Response(serializer.data, status=status.HTTP_200_OK)


class UpdateMeView(APIView):
    """
    PUT /api/v1/users/me/

    Update current user's profile.
    Allowed: bio, address, phone, profile_image, first_name, last_name
    Cannot change: role, classification, provider_id (except through relocation).
    """
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [JSONParser, FormParser, MultiPartParser]

    @swagger_auto_schema(
        operation_description='Update current user profile.',
        request_body=UserProfileUpdateSerializer,
        responses={
            200: openapi.Response('Profile updated', UserMeSerializer),
            400: 'Validation error',
        }
    )
    def put(self, request: Request) -> Response:
        """Handle profile update."""
        serializer = UserProfileUpdateSerializer(
            instance=request.user,
            data=request.data,
            partial=True
        )
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        # Refresh tokens after profile update (claims may change)
        tokens = get_custom_token(user)

        return Response({
            'user': UserMeSerializer(user).data,
            'tokens': tokens,
        }, status=status.HTTP_200_OK)

    def patch(self, request: Request) -> Response:
        """Handle partial profile update."""
        return self.put(request)


class ProfileCompleteView(APIView):
    """
    POST /api/v1/users/profile/complete/

    Complete user profile with documents (Multipart/Form-Data).
    Sets vetting_status to PENDING for providers/individuals.
    """
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @swagger_auto_schema(
        operation_description='Complete user profile with identity document and certifications.',
        request_body=ProfileCompleteSerializer,
        responses={
            200: openapi.Response('Profile submitted for review', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'success': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'message': openapi.Schema(type=openapi.TYPE_STRING),
                    'vettingStatus': openapi.Schema(type=openapi.TYPE_STRING),
                }
            )),
            400: 'Validation error',
        }
    )
    def post(self, request: Request) -> Response:
        """Handle profile completion with document uploads."""
        serializer = ProfileCompleteSerializer(
            instance=request.user,
            data=request.data,
            partial=True
        )
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        return Response({
            'success': True,
            'message': 'Profile submitted for review. Dashboard locked until approved.',
            'vettingStatus': user.vetting_status,
            'profileComplete': user.profile_complete,
        }, status=status.HTTP_200_OK)


class ProfileDocumentsView(APIView):
    """
    POST /api/v1/users/profile/documents/

    Upload additional profile documents to S3 using the upload handlers.
    """
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    @swagger_auto_schema(
        operation_description='Upload profile documents to S3.',
        request_body=ProfileDocumentSerializer,
        responses={
            201: openapi.Response('Document uploaded successfully'),
            400: 'Upload failed',
        }
    )
    def post(self, request: Request) -> Response:
        """Handle document upload using dedicated upload handlers."""
        serializer = ProfileDocumentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        doc_file = serializer.validated_data['document']
        doc_type = serializer.validated_data['document_type']
        user = request.user

        try:
            if doc_type == 'identity':
                s3_key = handle_identity_document_upload(user, doc_file)
            elif doc_type == 'certification':
                s3_keys = handle_certifications_upload(user, [doc_file])
                s3_key = s3_keys[0] if s3_keys else None
            else:
                return Response(
                    {'error': f'Unknown document type: {doc_type}'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Generate pre-signed URL for immediate viewing
            presigned_url = generate_presigned_url(s3_key, expiration=900)

            return Response({
                'document_url': s3_key,
                'presigned_url': presigned_url,
                'document_type': doc_type,
                'message': 'Document uploaded successfully.',
            }, status=status.HTTP_201_CREATED)

        except ValidationError as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            logger.error(f"Document upload failed: {e}")
            return Response(
                {'error': f'Upload failed: {str(e)}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class AvailableProvidersView(APIView):
    """
    GET /api/v1/providers/available/

    List all APPROVED providers that an individual can apply to.
    Filter: vetting_status='APPROVED', role='PROVIDER'
    Includes: provider name, classification, industry types they cover.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='List approved providers for selection.',
        responses={
            200: openapi.Response('List of available providers', schema=openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Schema(type=openapi.TYPE_OBJECT)
            )),
        }
    )
    def get(self, request: Request) -> Response:
        """List all approved providers."""
        providers = User.objects.filter(
            role=UserRole.PROVIDER,
            vetting_status=VettingStatus.APPROVED
        ).order_by('created_at')

        serializer = ProviderListSerializer(providers, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class SelectProviderView(APIView):
    """
    POST /api/v1/users/select-provider/

    Individual selects a new provider.
    Validation: Individual must be REJECTED by previous provider or new signup.
    Process: Set individual.provider_id = providerId, set vetting_status='PENDING'
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Select a new provider (for rejected or new individuals).',
        request_body=SelectProviderSerializer,
        responses={
            200: openapi.Response('Provider selected', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'success': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'providerId': openapi.Schema(type=openapi.TYPE_STRING),
                    'vettingStatus': openapi.Schema(type=openapi.TYPE_STRING),
                }
            )),
            403: 'Only individuals can select providers',
            400: 'Invalid provider or status',
        }
    )
    def post(self, request: Request) -> Response:
        """Handle provider selection by an individual."""
        user = request.user

        if user.role != UserRole.INDIVIDUAL:
            return Response(
                {'error': 'Only individuals can select providers.'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Allow selection if: REJECTED, INCOMPLETE, or APPROVED (but no provider)
        if user.vetting_status not in (
            VettingStatus.REJECTED,
            VettingStatus.INCOMPLETE,
        ) and user.provider_id is not None:
            return Response(
                {
                    'error': 'You already have a provider. '
                             'Use relocation to switch providers.',
                    'code': 'provider_already_assigned'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = SelectProviderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        provider_id = serializer.validated_data['provider_id']

        try:
            provider = User.objects.get(
                id=provider_id,
                role=UserRole.PROVIDER,
                vetting_status=VettingStatus.APPROVED
            )
        except User.DoesNotExist:
            return Response(
                {'error': 'Provider not found or not approved.'},
                status=status.HTTP_404_NOT_FOUND
            )

        with transaction.atomic():
            user.provider_id = provider
            user.vetting_status = VettingStatus.PENDING
            # Set profile to complete if selecting a provider (they've filled in info)
            if not user.profile_complete:
                user.profile_complete = True
            user.save(update_fields=['provider_id', 'vetting_status', 'profile_complete', 'updated_at'])

        # Create notification for provider
        Notification.create_notification(
            user=provider,
            title='New Individual Application',
            message=f'{user.full_name} has selected you as their provider. '
                    f'Please review their profile for approval.',
            notification_type='VETTING',
        )

        logger.info(f"Individual {user.id} selected provider {provider_id}")

        return Response({
            'success': True,
            'providerId': str(provider_id),
            'vettingStatus': user.vetting_status,
            'message': 'Provider selected. Your profile is pending provider approval.',
        }, status=status.HTTP_200_OK)


class RelocationRequestView(APIView):
    """
    POST /api/v1/users/relocate/

    Individual requests relocation to a different provider.
    Requires: requestedProviderId, newLocationCoords, proofDocument (optional)
    Creates a RelocationRequest with status=PENDING_ADMIN_APPROVAL.
    """
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @swagger_auto_schema(
        operation_description='Request relocation to a new provider (requires admin approval).',
        request_body=RelocationRequestCreateSerializer,
        responses={
            201: openapi.Response('Relocation request created', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'requestId': openapi.Schema(type=openapi.TYPE_STRING),
                    'status': openapi.Schema(type=openapi.TYPE_STRING),
                }
            )),
            403: 'Only individuals can request relocation',
            400: 'Validation error',
        }
    )
    def post(self, request: Request) -> Response:
        """Create relocation request."""
        user = request.user

        if user.role != UserRole.INDIVIDUAL:
            return Response(
                {'error': 'Only individuals can request relocation.'},
                status=status.HTTP_403_FORBIDDEN
            )

        if not user.provider_id:
            return Response(
                {'error': 'You must have a current provider to request relocation.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = RelocationRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        requested_provider_id = serializer.validated_data['requested_provider_id']
        new_location_coords = serializer.validated_data['new_location_coords']
        proof_document = request.FILES.get('proof_document') or request.FILES.get('proofDocument')

        # Check for same provider
        if str(user.provider_id_id) == str(requested_provider_id):
            return Response(
                {'error': 'Cannot relocate to your current provider.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            from apps.vetting.services import request_relocation
            relocation = request_relocation(
                individual=user,
                requested_provider_id=str(requested_provider_id),
                new_location_coords=new_location_coords,
                proof_document=proof_document,
            )

            return Response({
                'requestId': str(relocation.id),
                'status': 'PENDING_ADMIN_APPROVAL',
                'message': 'Relocation request submitted for admin approval.',
            }, status=status.HTTP_201_CREATED)

        except Exception as e:
            logger.error(f"Relocation request failed: {e}")
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )


class NotificationListView(APIView):
    """
    GET /api/v1/notifications/

    List the current user's notifications.
    Supports ?unread_only=true query param.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='List user notifications.',
        responses={
            200: openapi.Response('List of notifications', schema=openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Schema(type=openapi.TYPE_OBJECT)
            )),
        }
    )
    def get(self, request: Request) -> Response:
        """List notifications for the current user."""
        notifications = request.user.notifications.all()

        # Filter by unread only if requested
        unread_only = request.query_params.get('unread_only', '').lower() == 'true'
        if unread_only:
            notifications = notifications.filter(is_read=False)

        # Pagination
        page = int(request.query_params.get('page', 1))
        limit = min(int(request.query_params.get('limit', 20)), 100)
        start = (page - 1) * limit
        end = start + limit
        total = notifications.count()

        notifications = notifications[start:end]
        serializer = NotificationSerializer(notifications, many=True)

        return Response({
            'results': serializer.data,
            'total': total,
            'page': page,
            'limit': limit,
            'unread_count': Notification.get_unread_count(request.user),
        }, status=status.HTTP_200_OK)


class MarkNotificationReadView(APIView):
    """
    PUT /api/v1/notifications/<id>/read/

    Mark a specific notification as read.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Mark a notification as read.',
        responses={
            200: openapi.Response('Notification marked as read'),
            404: 'Notification not found',
        }
    )
    def put(self, request: Request, pk: str) -> Response:
        """Mark notification as read."""
        try:
            notification = Notification.objects.get(id=pk, user=request.user)
        except Notification.DoesNotExist:
            return Response(
                {'error': 'Notification not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        notification.mark_as_read()

        return Response({
            'success': True,
            'message': 'Notification marked as read.',
        }, status=status.HTTP_200_OK)


class UnreadNotificationCountView(APIView):
    """
    GET /api/v1/notifications/unread-count/

    Get the count of unread notifications for the current user.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Get unread notification count.',
        responses={
            200: openapi.Response('Unread count', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'unread_count': openapi.Schema(type=openapi.TYPE_INTEGER),
                }
            )),
        }
    )
    def get(self, request: Request) -> Response:
        """Return unread notification count."""
        count = Notification.get_unread_count(request.user)
        return Response({'unread_count': count}, status=status.HTTP_200_OK)


class ForgotPasswordView(APIView):
    """
    POST /api/v1/auth/forgot-password/

    Send password reset email.
    """
    permission_classes = [permissions.AllowAny]

    @swagger_auto_schema(
        operation_description='Request password reset email.',
        request_body=ForgotPasswordSerializer,
        responses={
            200: openapi.Response('Reset email sent if user exists'),
        }
    )
    def post(self, request: Request) -> Response:
        """Handle forgot password request."""
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data['email']

        try:
            user = User.objects.get(email__iexact=email)
            # TODO: Send actual email with reset token
            logger.info(f"Password reset requested for {email}")
        except User.DoesNotExist:
            # Don't reveal whether email exists
            pass

        return Response({
            'message': 'If an account with that email exists, a reset link has been sent.'
        }, status=status.HTTP_200_OK)


class ResetPasswordView(APIView):
    """
    POST /api/v1/auth/reset-password/

    Reset password using token from email.
    """
    permission_classes = [permissions.AllowAny]

    @swagger_auto_schema(
        operation_description='Reset password using token.',
        request_body=ResetPasswordSerializer,
        responses={
            200: openapi.Response('Password reset successful'),
            400: 'Invalid token or password',
        }
    )
    def post(self, request: Request) -> Response:
        """Handle password reset."""
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # TODO: Validate token and reset password
        # token = serializer.validated_data['token']
        # new_password = serializer.validated_data['new_password']

        return Response({
            'message': 'Password reset successful.'
        }, status=status.HTTP_200_OK)


class UserLocationUpdateView(APIView):
    """
    PUT /api/v1/users/location/

    Update user's location PointField.
    Used by mobile app to update worker/customer location.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Update user location coordinates.',
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                'lat': openapi.Schema(type=openapi.TYPE_NUMBER, description='Latitude (-90 to 90)'),
                'lng': openapi.Schema(type=openapi.TYPE_NUMBER, description='Longitude (-180 to 180)'),
            },
            required=['lat', 'lng'],
        ),
        responses={
            200: openapi.Response('Location updated', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'success': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'location': openapi.Schema(type=openapi.TYPE_OBJECT),
                }
            )),
            400: 'Invalid coordinates',
        }
    )
    def put(self, request: Request) -> Response:
        """Update user location."""
        lat = request.data.get('lat')
        lng = request.data.get('lng')

        if lat is None or lng is None:
            return Response(
                {'error': 'lat and lng are required.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            lat = float(lat)
            lng = float(lng)
        except (ValueError, TypeError):
            return Response(
                {'error': 'lat and lng must be valid numbers.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
            return Response(
                {'error': 'Invalid coordinate range. lat: [-90, 90], lng: [-180, 180]'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            from django.contrib.gis.geos import Point
            point = Point(lng, lat, srid=4326)
            user = request.user
            user.location = point
            user.save(update_fields=['location', 'updated_at'])

            return Response({
                'success': True,
                'location': {'lat': lat, 'lng': lng},
                'message': 'Location updated successfully.',
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f'Location update failed: {e}')
            return Response(
                {'error': f'Failed to update location: {str(e)}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class AIProfileGenerateView(APIView):
    """
    POST /api/v1/users/generate-profile/

    Generate a professional profile using AI.
    Rate limited: 5 requests per hour per user.
    For Secondary/Tertiary classifications only.
    """
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [AIRateThrottle]

    @swagger_auto_schema(
        operation_description='Generate professional profile using AI (5 req/hour limit).',
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                'industry_type': openapi.Schema(type=openapi.TYPE_STRING, description='Industry type'),
                'profession_skill': openapi.Schema(type=openapi.TYPE_STRING, description='Profession/skill'),
                'classification': openapi.Schema(type=openapi.TYPE_STRING, description='SECONDARY or TERTIARY'),
            },
            required=['industry_type', 'profession_skill', 'classification'],
        ),
        responses={
            200: openapi.Response('Generated profile', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'bio': openapi.Schema(type=openapi.TYPE_STRING),
                    'skills': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_STRING)),
                    'certifications': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_STRING)),
                    'years_experience': openapi.Schema(type=openapi.TYPE_STRING),
                    'education': openapi.Schema(type=openapi.TYPE_STRING),
                }
            )),
            429: 'Rate limit exceeded',
        }
    )
    def post(self, request: Request) -> Response:
        """Generate AI profile."""
        industry_type = request.data.get('industry_type')
        profession_skill = request.data.get('profession_skill')
        classification = request.data.get('classification')

        if not all([industry_type, profession_skill, classification]):
            return Response(
                {'error': 'industry_type, profession_skill, and classification are required.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        service = AIProfileService()
        result = service.generate_profile(
            user_id=str(request.user.id),
            industry_type=industry_type,
            profession_skill=profession_skill,
            classification=classification.upper(),
        )

        if 'error' in result:
            status_code = status.HTTP_429_TOO_MANY_REQUESTS if result.get('code') == 'rate_limited' else status.HTTP_400_BAD_REQUEST
            return Response(result, status=status_code)

        return Response(result, status=status.HTTP_200_OK)


class AIProfessionSuggestView(APIView):
    """
    POST /api/v1/admin/ai/suggest-professions/

    Admin only: AI suggestion for professions to expand taxonomy.
    Rate limited: 5 requests per hour per admin.
    """
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [AIRateThrottle]

    @swagger_auto_schema(
        operation_description='AI-suggest professions for taxonomy expansion (Admin only).',
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                'industry_type': openapi.Schema(type=openapi.TYPE_STRING, description='Industry type'),
                'classification': openapi.Schema(type=openapi.TYPE_STRING, description='PRIMARY, SECONDARY, or TERTIARY'),
            },
            required=['industry_type', 'classification'],
        ),
        responses={
            200: openapi.Response('Profession suggestions', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'professions': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_STRING)),
                }
            )),
            403: 'Admin access required',
            429: 'Rate limit exceeded',
        }
    )
    def post(self, request: Request) -> Response:
        """Suggest professions using AI (admin only)."""
        # RBAC: Admin only
        if not request.user.is_admin:
            return Response(
                {'error': 'Admin access required.'},
                status=status.HTTP_403_FORBIDDEN
            )

        industry_type = request.data.get('industry_type')
        classification = request.data.get('classification')

        if not all([industry_type, classification]):
            return Response(
                {'error': 'industry_type and classification are required.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        service = AIProfileService()
        result = service.suggest_professions(
            user_id=str(request.user.id),
            industry_type=industry_type,
            classification=classification.upper(),
        )

        if 'error' in result:
            status_code = status.HTTP_429_TOO_MANY_REQUESTS if result.get('code') == 'rate_limited' else status.HTTP_400_BAD_REQUEST
            return Response(result, status=status_code)

        return Response(result, status=status.HTTP_200_OK)


class WorkerReviewsView(APIView):
    """
    GET /api/v1/users/<id>/reviews/

    Return reviews for a worker/provider.
    Includes average rating and pagination.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Get reviews for a worker/provider.',
        manual_parameters=[
            openapi.Parameter('page', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=1),
            openapi.Parameter('limit', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=20),
        ],
        responses={
            200: 'Reviews with average rating',
            404: 'User not found',
        }
    )
    def get(self, request: Request, pk: str) -> Response:
        """Get reviews for a specific worker/provider."""
        from apps.services.models import Review
        from apps.services.serializers import ReviewListSerializer

        try:
            user = User.objects.get(id=pk)
        except User.DoesNotExist:
            return Response(
                {'error': 'User not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        reviews = Review.objects.filter(reviewee=user).select_related('reviewer')

        # Pagination
        page = int(request.query_params.get('page', 1))
        limit = min(int(request.query_params.get('limit', 20)), 100)
        start = (page - 1) * limit
        end = start + limit
        total = reviews.count()

        reviews = reviews[start:end]
        serializer = ReviewListSerializer(reviews, many=True)

        # Calculate average rating
        review_stats = Review.get_average_rating(user)

        return Response({
            'reviews': serializer.data,
            'average_rating': review_stats['average_rating'],
            'total_reviews': review_stats['total_reviews'],
            'rating_breakdown': review_stats['rating_breakdown'],
            'pagination': {
                'page': page,
                'limit': limit,
                'total': total,
                'total_pages': (total + limit - 1) // limit if total > 0 else 1,
            },
        }, status=status.HTTP_200_OK)


# ── FCM Token Management ────────────────────────────────────────────────

class FCMTokenView(APIView):
    """
    POST /api/v1/users/fcm-token/
    DELETE /api/v1/users/fcm-token/

    Store or clear the user's FCM token for push notifications.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Store/update FCM registration token for push notifications.',
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                'fcm_token': openapi.Schema(
                    type=openapi.TYPE_STRING,
                    description='Firebase Cloud Messaging registration token'
                ),
            },
            required=['fcm_token'],
        ),
        responses={
            200: 'Token stored successfully',
            400: 'Missing fcm_token',
        }
    )
    def post(self, request: Request) -> Response:
        """Store or update FCM token."""
        fcm_token = request.data.get('fcm_token')
        if not fcm_token:
            return Response(
                {'error': 'fcm_token is required.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        request.user.fcm_token = fcm_token
        request.user.save(update_fields=['fcm_token'])

        logger.info(f"FCM token stored for user {request.user.id}")
        return Response({
            'success': True,
            'message': 'FCM token stored successfully.',
        }, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_description='Clear FCM token (e.g., on logout).',
        responses={200: 'Token cleared'}
    )
    def delete(self, request: Request) -> Response:
        """Clear FCM token."""
        if request.user.fcm_token:
            request.user.fcm_token = None
            request.user.save(update_fields=['fcm_token'])

        logger.info(f"FCM token cleared for user {request.user.id}")
        return Response({
            'success': True,
            'message': 'FCM token cleared successfully.',
        }, status=status.HTTP_200_OK)


# ── Provider Meeting Views ──────────────────────────────────────────────

class MeetingListProviderView(APIView):
    """
    GET /api/v1/meetings/

    List upcoming meetings for the authenticated provider.
    Includes attendance status.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='List upcoming meetings for current provider.',
        responses={200: 'List of meetings with attendance status'}
    )
    def get(self, request: Request) -> Response:
        """Get upcoming meetings for this provider."""
        from .meetings import ProviderMeeting

        # Only providers and individuals can view meetings
        if request.user.role not in (UserRole.PROVIDER, UserRole.INDIVIDUAL):
            return Response(
                {'error': 'Only providers can view meetings.'},
                status=status.HTTP_403_FORBIDDEN
            )

        meetings = ProviderMeeting.get_upcoming_for_provider(request.user)

        # Get attendance records for this provider
        attendance_map = {
            str(a.meeting_id): {
                'attended': a.attended,
                'joinedAt': a.joined_at.isoformat() if a.joined_at else None,
            }
            for a in request.user.meeting_attendances.filter(
                meeting__in=meetings
            )
        }

        results = []
        for meeting in meetings:
            results.append({
                'id': str(meeting.id),
                'title': meeting.title,
                'description': meeting.description,
                'scheduledAt': meeting.scheduled_at.isoformat(),
                'durationMinutes': meeting.duration_minutes,
                'meetingLink': meeting.meeting_link,
                'segment': meeting.segment,
                'isCancelled': meeting.is_cancelled,
                'attendance': attendance_map.get(str(meeting.id), {
                    'attended': False,
                    'joinedAt': None,
                }),
            })

        return Response({
            'meetings': results,
            'total': len(results),
        }, status=status.HTTP_200_OK)


class MeetingAttendView(APIView):
    """
    POST /api/v1/meetings/<id>/attend/

    Mark provider as attending a meeting.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Mark attendance for a meeting.',
        responses={200: 'Attendance marked', 404: 'Meeting not found'}
    )
    def post(self, request: Request, pk: str) -> Response:
        """Mark attendance for a meeting."""
        from .meetings import MeetingAttendance, ProviderMeeting

        try:
            meeting = ProviderMeeting.objects.get(id=pk)
        except ProviderMeeting.DoesNotExist:
            return Response(
                {'error': 'Meeting not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if meeting.is_cancelled:
            return Response(
                {'error': 'Meeting has been cancelled.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            attendance = MeetingAttendance.objects.get(
                meeting=meeting,
                provider=request.user
            )
            attendance.mark_attended()
        except MeetingAttendance.DoesNotExist:
            return Response(
                {'error': 'You are not invited to this meeting.'},
                status=status.HTTP_403_FORBIDDEN
            )

        return Response({
            'success': True,
            'message': 'Attendance marked.',
            'meetingId': str(pk),
        }, status=status.HTTP_200_OK)


class MeetingListAdminView(APIView):
    """
    GET /api/v1/admin/meetings/
    POST /api/v1/admin/meetings/

    Admin: List all meetings with attendance stats, or create a new meeting.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='List all meetings with attendance stats (Admin only).',
        responses={200: 'List of meetings with stats', 403: 'Admin only'}
    )
    def get(self, request: Request) -> Response:
        """Get all meetings with attendance stats."""
        if not request.user.is_admin:
            return Response(
                {'error': 'Admin access required.'},
                status=status.HTTP_403_FORBIDDEN
            )

        from .meetings import ProviderMeeting

        meetings = ProviderMeeting.objects.select_related('host').prefetch_related(
            'attendances'
        ).order_by('-scheduled_at')

        # Filter by status
        status_filter = request.query_params.get('status')
        if status_filter == 'upcoming':
            from django.utils import timezone
            meetings = meetings.filter(
                scheduled_at__gt=timezone.now(),
                is_cancelled=False
            )
        elif status_filter == 'past':
            from django.utils import timezone
            meetings = meetings.filter(scheduled_at__lte=timezone.now())
        elif status_filter == 'cancelled':
            meetings = meetings.filter(is_cancelled=True)

        results = []
        for meeting in meetings:
            results.append({
                'id': str(meeting.id),
                'title': meeting.title,
                'description': meeting.description,
                'scheduledAt': meeting.scheduled_at.isoformat(),
                'durationMinutes': meeting.duration_minutes,
                'meetingLink': meeting.meeting_link,
                'segment': meeting.segment,
                'hostId': str(meeting.host_id),
                'isCancelled': meeting.is_cancelled,
                'createdAt': meeting.created_at.isoformat(),
                'stats': {
                    'totalInvited': meeting.total_invited,
                    'attendanceCount': meeting.attendance_count,
                },
            })

        return Response({
            'meetings': results,
            'total': len(results),
        }, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_description='Create a new provider meeting (Admin only). '
                             'Sends push notifications to all target providers.',
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                'title': openapi.Schema(type=openapi.TYPE_STRING),
                'description': openapi.Schema(type=openapi.TYPE_STRING),
                'scheduled_at': openapi.Schema(type=openapi.TYPE_STRING, format='date-time'),
                'duration_minutes': openapi.Schema(type=openapi.TYPE_INTEGER, default=60),
                'meeting_link': openapi.Schema(type=openapi.TYPE_STRING, format='uri'),
                'segment': openapi.Schema(
                    type=openapi.TYPE_STRING,
                    enum=['ALL', 'PRIMARY', 'SECONDARY', 'TERTIARY', 'REGION_A', 'REGION_B'],
                    default='ALL'
                ),
            },
            required=['title', 'scheduled_at'],
        ),
        responses={
            201: 'Meeting created and notifications sent',
            400: 'Validation error',
            403: 'Admin only',
        }
    )
    def post(self, request: Request) -> Response:
        """Create a new meeting and notify target providers."""
        if not request.user.is_admin:
            return Response(
                {'error': 'Admin access required.'},
                status=status.HTTP_403_FORBIDDEN
            )

        from .meetings import ProviderMeeting
        from .notifications import notify_meeting_reminder

        data = request.data
        title = data.get('title', '').strip()
        description = data.get('description', '').strip()
        scheduled_at = data.get('scheduled_at')
        duration_minutes = data.get('duration_minutes', 60)
        meeting_link = data.get('meeting_link', '').strip()
        segment = data.get('segment', ProviderMeeting.SEGMENT_ALL)

        if not title:
            return Response(
                {'error': 'title is required.'},
                status=status.HTTP_400_BAD_REQUEST
            )
        if not scheduled_at:
            return Response(
                {'error': 'scheduled_at is required.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Parse scheduled_at
        from django.utils.dateparse import parse_datetime
        parsed_scheduled = parse_datetime(scheduled_at)
        if not parsed_scheduled:
            return Response(
                {'error': 'Invalid scheduled_at format. Use ISO 8601 format.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Validate segment
        valid_segments = [choice[0] for choice in ProviderMeeting.SEGMENT_CHOICES]
        if segment not in valid_segments:
            return Response(
                {'error': f'Invalid segment. Choose from: {valid_segments}'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Auto-generate meeting link if not provided (placeholder for Zoom API)
        if not meeting_link:
            meeting_link = f'https://meet.workerscorner.com/{title.lower().replace(" ", "-")}-{parsed_scheduled.strftime("%Y%m%d")}'

        with transaction.atomic():
            meeting = ProviderMeeting.objects.create(
                title=title,
                description=description,
                scheduled_at=parsed_scheduled,
                duration_minutes=duration_minutes,
                meeting_link=meeting_link,
                host=request.user,
                segment=segment,
            )

            # Invite target providers
            invited_count = meeting.invite_providers()

        # Send push notifications to invited providers (outside transaction)
        providers = meeting.get_target_providers()
        notified_count = 0
        for provider in providers:
            try:
                success = notify_meeting_reminder(meeting, provider)
                if success:
                    notified_count += 1
            except Exception as e:
                logger.error(f"Failed to notify provider {provider.id}: {e}")

        logger.info(
            f"Meeting {meeting.id} created by admin {request.user.id}: "
            f"invited={invited_count}, notified={notified_count}"
        )

        return Response({
            'success': True,
            'meetingId': str(meeting.id),
            'invitedCount': invited_count,
            'notifiedCount': notified_count,
            'meeting': {
                'id': str(meeting.id),
                'title': meeting.title,
                'scheduledAt': meeting.scheduled_at.isoformat(),
                'meetingLink': meeting.meeting_link,
                'segment': meeting.segment,
            }
        }, status=status.HTTP_201_CREATED)


class MeetingCancelAdminView(APIView):
    """
    POST /api/v1/admin/meetings/<id>/cancel/

    Admin: Cancel a meeting.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Cancel a meeting (Admin only).',
        responses={200: 'Meeting cancelled', 403: 'Admin only', 404: 'Not found'}
    )
    def post(self, request: Request, pk: str) -> Response:
        """Cancel a meeting."""
        if not request.user.is_admin:
            return Response(
                {'error': 'Admin access required.'},
                status=status.HTTP_403_FORBIDDEN
            )

        from .meetings import ProviderMeeting

        try:
            meeting = ProviderMeeting.objects.get(id=pk)
        except ProviderMeeting.DoesNotExist:
            return Response(
                {'error': 'Meeting not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if meeting.is_cancelled:
            return Response(
                {'error': 'Meeting is already cancelled.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        meeting.cancel()

        return Response({
            'success': True,
            'message': 'Meeting cancelled.',
            'meetingId': str(pk),
        }, status=status.HTTP_200_OK)
