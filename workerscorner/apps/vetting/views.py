"""
Views for the Vetting app.

Handles provider/individual vetting workflows, relocation approvals,
and admin/provider decision endpoints using the vetting services layer.
"""

import logging

from django.conf import settings
from django.utils import timezone
from django.db import transaction
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import permissions, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.users.models import User, UserRole, VettingStatus
from apps.users.upload_handlers import generate_presigned_url

from .models import RelocationRequest, RelocationStatus, VettingDecision, VettingRecord
from .serializers import (
    IndividualPendingSerializer,
    ProviderPendingSerializer,
    RelocationDecisionSerializer,
    RelocationRequestSerializer,
    VettingDecisionSerializer,
    VettingRecordSerializer,
)
from .services import (
    PermissionDenied,
    InvalidTransition,
    ResourceNotFound,
    approve_individual,
    approve_provider,
    approve_relocation,
    reject_individual,
    reject_provider,
    reject_relocation,
)

logger = logging.getLogger(__name__)


class PendingProvidersView(APIView):
    """
    GET /api/v1/vetting/providers/pending/

    Admin Only: List all providers with PENDING vetting status.
    Filter: role=PROVIDER, vetting_status=PENDING, classification in (SECONDARY, TERTIARY)
    Returns: Array of Provider objects with user details + pre-signed document URLs.
    Supports pagination via ?page and ?limit query params.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='List pending providers (Admin only).',
        manual_parameters=[
            openapi.Parameter('page', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=1),
            openapi.Parameter('limit', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=20),
        ],
        responses={200: 'List of pending providers with document URLs'}
    )
    def get(self, request: Request) -> Response:
        """List pending providers with pre-signed document URLs."""
        if request.user.role != UserRole.ADMIN:
            return Response(
                {'error': 'Admin access required.', 'code': 'admin_required'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Pagination
        page = int(request.query_params.get('page', 1))
        limit = min(int(request.query_params.get('limit', 20)), 100)
        start = (page - 1) * limit
        end = start + limit

        providers = User.objects.filter(
            role=UserRole.PROVIDER,
            vetting_status=VettingStatus.PENDING,
            classification__in=(Classification.SECONDARY, Classification.TERTIARY)
        ).order_by('created_at')

        total = providers.count()
        providers = providers[start:end]

        data = []
        for provider in providers:
            doc_url = generate_presigned_url(provider.identity_document_url, expiration=900) if provider.identity_document_url else None
            cert_urls = [
                generate_presigned_url(url, expiration=900)
                for url in (provider.certification_urls or [])
            ]
            data.append({
                'id': str(provider.id),
                'email': provider.email,
                'full_name': provider.full_name,
                'phone': provider.phone,
                'classification': provider.classification,
                'bio': provider.bio,
                'address': provider.address,
                'identity_document_url': doc_url,
                'certification_urls': [u for u in cert_urls if u],
                'created_at': provider.created_at.isoformat(),
            })

        return Response({
            'results': data,
            'total': total,
            'page': page,
            'limit': limit,
        }, status=status.HTTP_200_OK)


class ProviderDecisionView(APIView):
    """
    POST /api/v1/vetting/providers/<id>/decision/

    Admin Only: Approve or reject a provider.
    Validation: Only Admin can call this.
    Process: Update user.vetting_status, create VettingRecord, send notification.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Approve/reject a provider (Admin only).',
        request_body=VettingDecisionSerializer,
        responses={
            200: openapi.Response('Decision recorded', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'success': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'newStatus': openapi.Schema(type=openapi.TYPE_STRING),
                }
            )),
            403: 'Admin access required',
            404: 'Provider not found',
        }
    )
    def post(self, request: Request, pk: str) -> Response:
        """Make vetting decision on a provider."""
        if request.user.role != UserRole.ADMIN:
            return Response(
                {'error': 'Admin access required.', 'code': 'admin_required'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = VettingDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        decision = serializer.validated_data['decision']
        reason = serializer.validated_data.get('reason', '')

        try:
            if decision == VettingDecision.APPROVED:
                record = approve_provider(request.user, pk)
                new_status = VettingStatus.APPROVED
                message = 'Provider approved successfully.'
            else:
                record = reject_provider(request.user, pk, reason)
                new_status = VettingStatus.REJECTED
                message = f'Provider rejected. Reason: {reason}'

            return Response({
                'success': True,
                'newStatus': new_status,
                'provider_id': str(pk),
                'message': message,
            }, status=status.HTTP_200_OK)

        except PermissionDenied as e:
            return Response({'error': str(e)}, status=status.HTTP_403_FORBIDDEN)
        except ResourceNotFound as e:
            return Response({'error': str(e)}, status=status.HTTP_404_NOT_FOUND)
        except InvalidTransition as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


class PendingIndividualsView(APIView):
    """
    GET /api/v1/vetting/individuals/pending/

    Provider Only: List individuals assigned to this provider with vetting_status=PENDING.
    RBAC: Must have PROVIDER role, only see own individuals.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='List pending individuals (Provider only).',
        manual_parameters=[
            openapi.Parameter('page', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=1),
            openapi.Parameter('limit', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=20),
        ],
        responses={200: 'List of pending individuals'}
    )
    def get(self, request: Request) -> Response:
        """List pending individuals for the provider."""
        user = request.user
        if user.role not in (UserRole.PROVIDER, UserRole.ADMIN):
            return Response(
                {'error': 'Provider access required.', 'code': 'provider_required'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Pagination
        page = int(request.query_params.get('page', 1))
        limit = min(int(request.query_params.get('limit', 20)), 100)
        start = (page - 1) * limit
        end = start + limit

        queryset = User.objects.filter(
            role=UserRole.INDIVIDUAL,
            vetting_status=VettingStatus.PENDING
        )

        # Providers only see their own individuals; admins see all
        if user.role == UserRole.PROVIDER:
            queryset = queryset.filter(provider_id=user)

        queryset = queryset.order_by('created_at')
        total = queryset.count()
        individuals = queryset[start:end]

        data = []
        for individual in individuals:
            doc_url = generate_presigned_url(individual.identity_document_url, expiration=900) if individual.identity_document_url else None
            cert_urls = [
                generate_presigned_url(url, expiration=900)
                for url in (individual.certification_urls or [])
            ]
            data.append({
                'id': str(individual.id),
                'email': individual.email,
                'full_name': individual.full_name,
                'phone': individual.phone,
                'classification': individual.classification,
                'bio': individual.bio,
                'identity_document_url': doc_url,
                'certification_urls': [u for u in cert_urls if u],
                'created_at': individual.created_at.isoformat(),
            })

        return Response({
            'results': data,
            'total': total,
            'page': page,
            'limit': limit,
        }, status=status.HTTP_200_OK)


class IndividualDecisionView(APIView):
    """
    POST /api/v1/vetting/individuals/<id>/decision/

    Provider Only: Approve or reject an individual linked to them.
    Validation: Only the assigned provider can decide.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Approve/reject an individual (Provider only).',
        request_body=VettingDecisionSerializer,
        responses={
            200: openapi.Response('Decision recorded', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'success': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'newStatus': openapi.Schema(type=openapi.TYPE_STRING),
                }
            )),
            403: 'Provider access required or individual not linked',
            404: 'Individual not found',
        }
    )
    def post(self, request: Request, pk: str) -> Response:
        """Make vetting decision on an individual."""
        user = request.user
        if user.role not in (UserRole.PROVIDER, UserRole.ADMIN):
            return Response(
                {'error': 'Provider access required.', 'code': 'provider_required'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = VettingDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        decision = serializer.validated_data['decision']
        reason = serializer.validated_data.get('reason', '')

        try:
            if decision == VettingDecision.APPROVED:
                record = approve_individual(user, pk)
                new_status = VettingStatus.APPROVED
                message = 'Individual approved successfully.'
            else:
                record = reject_individual(user, pk, reason)
                new_status = VettingStatus.REJECTED
                message = f'Individual rejected. Reason: {reason}'

            return Response({
                'success': True,
                'newStatus': new_status,
                'individual_id': str(pk),
                'message': message,
            }, status=status.HTTP_200_OK)

        except PermissionDenied as e:
            return Response({'error': str(e)}, status=status.HTTP_403_FORBIDDEN)
        except ResourceNotFound as e:
            return Response({'error': str(e)}, status=status.HTTP_404_NOT_FOUND)
        except InvalidTransition as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


class PendingRelocationsView(APIView):
    """
    GET /api/v1/vetting/relocations/pending/

    Admin Only: List all pending relocation requests.
    Returns: Individual details, current/new provider info, proof document URL.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='List pending relocation requests (Admin only).',
        manual_parameters=[
            openapi.Parameter('page', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=1),
            openapi.Parameter('limit', openapi.IN_QUERY, type=openapi.TYPE_INTEGER, default=20),
        ],
        responses={200: 'List of pending relocation requests'}
    )
    def get(self, request: Request) -> Response:
        """List all pending relocation requests."""
        if request.user.role != UserRole.ADMIN:
            return Response(
                {'error': 'Admin access required.', 'code': 'admin_required'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Pagination
        page = int(request.query_params.get('page', 1))
        limit = min(int(request.query_params.get('limit', 20)), 100)
        start = (page - 1) * limit
        end = start + limit

        relocations = RelocationRequest.objects.filter(
            status=RelocationStatus.PENDING_ADMIN
        ).order_by('requested_at')

        total = relocations.count()
        relocations = relocations[start:end]

        serializer = RelocationRequestSerializer(relocations, many=True)

        return Response({
            'results': serializer.data,
            'total': total,
            'page': page,
            'limit': limit,
        }, status=status.HTTP_200_OK)


class RelocationDecisionView(APIView):
    """
    PUT /api/v1/vetting/relocations/<id>/decision/

    Admin Only: Approve or reject a relocation request.
    If APPROVED: Update individual.provider_id = requested_provider, create notification.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Approve/reject relocation (Admin only).',
        request_body=RelocationDecisionSerializer,
        responses={
            200: openapi.Response('Decision recorded', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'success': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                    'newProviderAssigned': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                }
            )),
            403: 'Admin access required',
            404: 'Relocation request not found',
        }
    )
    def put(self, request: Request, pk: str) -> Response:
        """Make relocation decision."""
        if request.user.role != UserRole.ADMIN:
            return Response(
                {'error': 'Admin access required.', 'code': 'admin_required'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = RelocationDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        decision = serializer.validated_data['decision']
        admin_notes = serializer.validated_data.get('admin_notes', '')

        try:
            if decision == RelocationStatus.APPROVED:
                relocation = approve_relocation(request.user, pk)
                new_provider_assigned = True
                message = 'Relocation approved. Individual transferred to new provider.'
            else:
                relocation = reject_relocation(request.user, pk, admin_notes)
                new_provider_assigned = False
                message = f'Relocation rejected{f": {admin_notes}" if admin_notes else "."}'

            return Response({
                'success': True,
                'newProviderAssigned': new_provider_assigned,
                'relocation_id': str(pk),
                'new_status': relocation.status,
                'message': message,
            }, status=status.HTTP_200_OK)

        except PermissionDenied as e:
            return Response({'error': str(e)}, status=status.HTTP_403_FORBIDDEN)
        except ResourceNotFound as e:
            return Response({'error': str(e)}, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Relocation decision failed: {e}")
            return Response(
                {'error': f'Decision failed: {str(e)}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
