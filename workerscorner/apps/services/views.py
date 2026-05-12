"""
Views for the Services app.

Handles service CRUD and geospatial search with PostGIS ST_DWithin,
service management, reviews, and my-services endpoints.
"""

import logging
from decimal import Decimal

from django.conf import settings
from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.core.cache import cache
from django.db.models import Avg
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import generics, permissions, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.users.models import UserRole, VettingStatus

from .models import PriceType, Review, Service
from .serializers import (
    ReviewCreateSerializer,
    ReviewListSerializer,
    ServiceCreateResponseSerializer,
    ServiceCreateSerializer,
    ServiceDetailSerializer,
    ServiceListSerializer,
    ServiceSearchSerializer,
    ServiceSerializer,
)
from .utils import (
    apply_filters,
    apply_sorting,
    build_search_cache_key,
    cache_search_results,
    create_point,
    get_cached_search_results,
    get_services_within_radius,
    get_user_services,
    has_active_bookings,
    invalidate_search_cache,
)

logger = logging.getLogger(__name__)


class ServiceListCreateView(APIView):
    """
    GET /api/v1/services/
    POST /api/v1/services/

    List services with geospatial search or create a new service.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Search services with geospatial filtering.',
        manual_parameters=[
            openapi.Parameter('lat', openapi.IN_QUERY, type=openapi.TYPE_NUMBER,
                            description='Customer latitude (required for geo search)'),
            openapi.Parameter('lng', openapi.IN_QUERY, type=openapi.TYPE_NUMBER,
                            description='Customer longitude (required for geo search)'),
            openapi.Parameter('radius_km', openapi.IN_QUERY, type=openapi.TYPE_INTEGER,
                            description='Search radius in km (default: 10)'),
            openapi.Parameter('classification', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                            description='Filter by PRIMARY, SECONDARY, TERTIARY'),
            openapi.Parameter('industry_type', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                            description='Filter by industry type'),
            openapi.Parameter('profession_skill', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                            description='Filter by specific skill/profession'),
            openapi.Parameter('price_type', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                            description='Filter by HOURLY, DAILY, WEEKLY, MONTHLY'),
            openapi.Parameter('min_rate', openapi.IN_QUERY, type=openapi.TYPE_NUMBER,
                            description='Minimum rate filter'),
            openapi.Parameter('max_rate', openapi.IN_QUERY, type=openapi.TYPE_NUMBER,
                            description='Maximum rate filter'),
            openapi.Parameter('sort_by', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                            description='Sort: distance (default), rating, price_asc, price_desc'),
            openapi.Parameter('page', openapi.IN_QUERY, type=openapi.TYPE_INTEGER,
                            description='Page number (default: 1)'),
            openapi.Parameter('limit', openapi.IN_QUERY, type=openapi.TYPE_INTEGER,
                            description='Results per page, max 100 (default: 20)'),
        ],
        responses={200: ServiceListSerializer(many=True)}
    )
    def get(self, request: Request) -> Response:
        """
        Search services with geospatial and filter support.

        CRITICAL: Only shows services from APPROVED providers/individuals.
        Uses PostGIS ST_DWithin with geography=true for accurate km distances.
        Results are cached for 5 minutes.
        """
        # Validate search parameters
        search_serializer = ServiceSearchSerializer(data=request.query_params)
        search_serializer.is_valid(raise_exception=True)
        params = search_serializer.validated_data

        lat = params.get('lat')
        lng = params.get('lng')

        # lat and lng are required for geospatial search
        if lat is None or lng is None:
            return Response(
                {'error': 'lat and lng are required query parameters.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Build cache key
        cache_params = {
            'lat': lat,
            'lng': lng,
            'radius_km': params.get('radius_km', 10),
            'sort_by': params.get('sort_by', 'distance'),
            'classification': params.get('classification', ''),
            'industry_type': params.get('industry_type', ''),
            'profession_skill': params.get('profession_skill', ''),
            'price_type': params.get('price_type', ''),
            'min_rate': str(params.get('min_rate', '')),
            'max_rate': str(params.get('max_rate', '')),
            'page': params.get('page', 1),
            'limit': params.get('limit', 20),
        }
        cache_key = build_search_cache_key(cache_params)

        # Try cache first
        cached = get_cached_search_results(cache_key)
        if cached:
            return Response(cached, status=status.HTTP_200_OK)

        # Create PostGIS point (SRID 4326)
        center_point = create_point(lat, lng)
        radius_km = params.get('radius_km', 10)

        # Build filters dict
        filters = {
            'industry': params.get('industry_type'),
            'classification': params.get('classification'),
            'profession_skill': params.get('profession_skill'),
            'price_type': params.get('price_type'),
            'min_rate': params.get('min_rate'),
            'max_rate': params.get('max_rate'),
        }
        # Remove None values
        filters = {k: v for k, v in filters.items() if v is not None}

        sort_by = params.get('sort_by', 'distance')

        # Execute geospatial query
        queryset = get_services_within_radius(
            center_point=center_point,
            radius_km=radius_km,
            filters=filters,
            sort_by=sort_by,
        )

        # Get total count before pagination
        total = queryset.count()

        # Pagination
        page = params.get('page', 1)
        limit = params.get('limit', 20)
        start = (page - 1) * limit
        end = start + limit
        total_pages = (total + limit - 1) // limit if total > 0 else 1

        services = queryset[start:end]

        # Serialize
        serializer = ServiceListSerializer(
            services, many=True, context={'request': request}
        )

        # Build response
        response_data = {
            'status': 'success',
            'data': {
                'services': serializer.data,
                'pagination': {
                    'page': page,
                    'limit': limit,
                    'total': total,
                    'total_pages': total_pages,
                },
                'search_meta': {
                    'center': {'lat': float(lat), 'lng': float(lng)},
                    'radius_km': radius_km,
                    'results_in_radius': total,
                },
            },
        }

        # Cache results
        cache_search_results(cache_key, response_data)

        return Response(response_data, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_description='Create a new service (Providers/Individuals only).',
        request_body=ServiceCreateSerializer,
        responses={201: ServiceCreateResponseSerializer, 403: 'Not authorized'}
    )
    def post(self, request: Request) -> Response:
        """
        Create a new service.

        RBAC: Only PROVIDER or INDIVIDUAL roles can create services.
        Validation: User must be APPROVED.
        """
        user = request.user

        # RBAC: Only providers/individuals can create services
        if user.role not in (UserRole.PROVIDER, UserRole.INDIVIDUAL):
            return Response(
                {
                    'error': 'Only providers and individuals can create services.',
                    'code': 'role_forbidden',
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # Check user can provide services (must be APPROVED)
        if not user.can_provide_services:
            return Response(
                {
                    'error': 'You must be an approved provider or individual to create services.',
                    'code': 'vetting_required',
                    'vetting_status': user.vetting_status,
                },
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = ServiceCreateSerializer(
            data=request.data,
            context={'request': request}
        )
        serializer.is_valid(raise_exception=True)
        service = serializer.save()

        # Invalidate search cache since new service added
        invalidate_search_cache()

        return Response({
            'service_id': str(service.id),
            'display_format': service.display_format,
            'status': 'active' if service.is_active else 'inactive',
        }, status=status.HTTP_201_CREATED)


class ServiceDetailView(APIView):
    """
    GET /api/v1/services/<id>/
    PUT /api/v1/services/<id>/
    DELETE /api/v1/services/<id>/

    Retrieve, update, or delete a service.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get_service(self, pk: str):
        """Get service by ID, returns None if not found."""
        try:
            return Service.objects.select_related('owner', 'taxonomy').get(id=pk)
        except Service.DoesNotExist:
            return None

    @swagger_auto_schema(
        operation_description='Get service details with optional distance.',
        manual_parameters=[
            openapi.Parameter('lat', openapi.IN_QUERY, type=openapi.TYPE_NUMBER,
                            description='Customer latitude for distance calculation'),
            openapi.Parameter('lng', openapi.IN_QUERY, type=openapi.TYPE_NUMBER,
                            description='Customer longitude for distance calculation'),
        ],
        responses={200: ServiceDetailSerializer, 404: 'Not found'}
    )
    def get(self, request: Request, pk: str) -> Response:
        """
        Retrieve a service.

        If lat/lng provided, includes distance from customer location.
        """
        service = self.get_service(pk)
        if not service:
            return Response(
                {'error': 'Service not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Check if service is active and owner is approved
        if not service.is_active or service.owner.vetting_status != VettingStatus.APPROVED:
            return Response(
                {'error': 'Service not found or unavailable.'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Calculate distance if lat/lng provided
        lat = request.query_params.get('lat')
        lng = request.query_params.get('lng')
        if lat is not None and lng is not None:
            try:
                customer_point = create_point(float(lat), float(lng))
                service = Service.objects.filter(id=pk).annotate(
                    distance=Distance('owner__location', customer_point)
                ).select_related('owner', 'taxonomy').first()
            except (ValueError, TypeError):
                pass

        serializer = ServiceDetailSerializer(service, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_description='Update a service (Owner only).',
        request_body=ServiceCreateSerializer,
        responses={200: ServiceSerializer, 403: 'Forbidden', 404: 'Not found'}
    )
    def put(self, request: Request, pk: str) -> Response:
        """
        Update a service.

        RBAC: Only the owner can update.
        Validation: Cannot change taxonomy (must delete and recreate).
        """
        service = self.get_service(pk)
        if not service:
            return Response(
                {'error': 'Service not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        # RBAC: Only owner can update
        if str(service.owner.id) != str(request.user.id):
            return Response(
                {'error': 'Only the service owner can update this service.'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = ServiceCreateSerializer(
            service,
            data=request.data,
            partial=True,
            context={'request': request}
        )
        serializer.is_valid(raise_exception=True)
        service = serializer.save()

        # Invalidate search cache
        invalidate_search_cache()

        return Response({
            'service_id': str(service.id),
            'display_format': service.display_format,
            'status': 'active' if service.is_active else 'inactive',
        }, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_description='Delete a service (Owner only, soft delete).',
        responses={204: 'Deleted', 403: 'Forbidden', 404: 'Not found', 409: 'Active bookings'}
    )
    def delete(self, request: Request, pk: str) -> Response:
        """
        Soft delete a service by setting is_active=False.

        RBAC: Only the owner can delete.
        Validation: Cannot delete if active bookings exist.
        """
        service = self.get_service(pk)
        if not service:
            return Response(
                {'error': 'Service not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        # RBAC: Only owner can delete
        if str(service.owner.id) != str(request.user.id):
            return Response(
                {'error': 'Only the service owner can delete this service.'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Check for active bookings
        if has_active_bookings(service):
            return Response(
                {
                    'error': 'Cannot delete service with active bookings. '
                             'Please complete or cancel active bookings first.',
                    'code': 'active_bookings',
                },
                status=status.HTTP_409_CONFLICT
            )

        # Soft delete
        service.is_active = False
        service.save(update_fields=['is_active', 'updated_at'])

        # Invalidate search cache
        invalidate_search_cache()

        return Response({
            'success': True,
            'message': 'Service deleted successfully.',
            'service_id': str(service.id),
        }, status=status.HTTP_200_OK)


class MyServicesView(APIView):
    """
    GET /api/v1/services/my-services/

    List current user's services.
    For providers: includes their individuals' services too.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='List current user\'s services.',
        responses={200: ServiceSerializer(many=True)}
    )
    def get(self, request: Request) -> Response:
        """List services for the current user."""
        services = get_user_services(request.user)

        page = int(request.query_params.get('page', 1))
        limit = min(int(request.query_params.get('limit', 20)), 100)
        start = (page - 1) * limit
        end = start + limit
        total = services.count()

        services = services[start:end]
        serializer = ServiceSerializer(services, many=True, context={'request': request})

        return Response({
            'services': serializer.data,
            'pagination': {
                'page': page,
                'limit': limit,
                'total': total,
                'total_pages': (total + limit - 1) // limit if total > 0 else 1,
            },
        }, status=status.HTTP_200_OK)


class ReviewCreateView(APIView):
    """
    POST /api/v1/services/reviews/

    Create a review for a completed booking.
    Only the customer who booked can review.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Create a review for a booking.',
        request_body=ReviewCreateSerializer,
        responses={201: ReviewListSerializer, 400: 'Validation error', 403: 'Forbidden'}
    )
    def post(self, request: Request) -> Response:
        """Create a review."""
        serializer = ReviewCreateSerializer(
            data=request.data,
            context={'request': request}
        )
        serializer.is_valid(raise_exception=True)
        review = serializer.save()

        return Response(
            ReviewListSerializer(review).data,
            status=status.HTTP_201_CREATED
        )



