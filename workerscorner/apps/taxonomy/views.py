"""
Views for the Taxonomy app.

Provides endpoints for browsing the taxonomy tree with classification filtering,
cached tree building with active service counts, and admin endpoints
for managing taxonomy entries.
"""

import logging
from typing import Any, Dict, List, Optional

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import generics, permissions, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Classification, Taxonomy
from .serializers import (
    TaxonomyCreateSerializer,
    TaxonomySerializer,
    TaxonomyTreeSerializer,
)

logger = logging.getLogger(__name__)

CACHE_KEY_TAXONOMY_TREE = 'taxonomy_tree_v2'
CACHE_TIMEOUT = 1800  # 30 minutes (per spec)


def get_active_service_counts() -> Dict[str, int]:
    """
    Get active service counts per profession_skill.

    Returns:
        Dict mapping "classification|industry_type|profession_skill" -> count
    """
    from apps.services.models import Service
    from apps.users.models import VettingStatus

    counts = Service.objects.filter(
        is_active=True,
        owner__vetting_status=VettingStatus.APPROVED,
    ).values(
        'taxonomy__classification',
        'taxonomy__industry_type',
        'taxonomy__profession_skill',
    ).annotate(
        count=Count('id')
    )

    result = {}
    for item in counts:
        key = f"{item['taxonomy__classification']}|{item['taxonomy__industry_type']}|{item['taxonomy__profession_skill']}"
        result[key] = item['count']

    return result


def build_taxonomy_tree(classification: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Build the taxonomy tree grouped by classification -> industry -> professions.

    Includes active service counts per profession. Uses select_related for
    efficiency and builds the tree in memory.

    Args:
        classification: Optional filter by classification tier.

    Returns:
        List of dictionaries with nested classification -> industry -> professions structure.
    """
    queryset = Taxonomy.objects.all().order_by('classification', 'industry_type', 'profession_skill')

    if classification:
        queryset = queryset.filter(classification=classification)

    # Get active service counts
    service_counts = get_active_service_counts()

    # Build nested tree structure in memory
    tree_map: Dict[str, Dict[str, Any]] = {}

    for entry in queryset:
        class_key = entry.classification

        if class_key not in tree_map:
            tree_map[class_key] = {
                'classification': class_key,
                'industries_map': {},
            }

        industry_key = entry.industry_type

        if industry_key not in tree_map[class_key]['industries_map']:
            tree_map[class_key]['industries_map'][industry_key] = {
                'industry_type': industry_key,
                'professions': [],
            }

        # Build count key
        count_key = f"{entry.classification}|{entry.industry_type}|{entry.profession_skill}"
        active_count = service_counts.get(count_key, 0)

        tree_map[class_key]['industries_map'][industry_key]['professions'].append({
            'id': str(entry.id),
            'name': entry.profession_skill,
            'active_services_count': active_count,
        })

    # Convert map to sorted list
    tree = []
    for class_key in sorted(tree_map.keys()):
        class_data = tree_map[class_key]
        industries = []
        for industry_key in sorted(class_data['industries_map'].keys()):
            industry_data = class_data['industries_map'][industry_key]
            industries.append({
                'industry_type': industry_data['industry_type'],
                'professions': industry_data['professions'],
            })

        tree.append({
            'classification': class_key,
            'industries': industries,
        })

    return tree


class TaxonomyListView(APIView):
    """
    GET /api/v1/taxonomy/
    POST /api/v1/taxonomy/

    Return the taxonomy tree grouped by classification -> industry -> professions.
    Supports optional ?classification= filter. Cached in Redis (30 min TTL).
    """
    permission_classes = [permissions.AllowAny]

    @swagger_auto_schema(
        operation_description='Get taxonomy tree with optional classification filter.',
        manual_parameters=[
            openapi.Parameter(
                'classification',
                openapi.IN_QUERY,
                description='Filter by classification (TERTIARY, SECONDARY, PRIMARY)',
                type=openapi.TYPE_STRING,
                required=False,
            ),
        ],
        responses={
            200: openapi.Response('Taxonomy tree', schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'status': openapi.Schema(type=openapi.TYPE_STRING),
                    'data': openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Schema(type=openapi.TYPE_OBJECT)),
                    'cached': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                },
            )),
        }
    )
    def get(self, request: Request) -> Response:
        """Return taxonomy tree, optionally filtered."""
        classification = request.query_params.get('classification', None)

        # Validate classification if provided
        if classification:
            classification = classification.upper()
            valid_classifications = [c[0] for c in Classification.choices]
            if classification not in valid_classifications:
                return Response(
                    {
                        'status': 'error',
                        'error': 'Invalid classification.',
                        'valid_choices': valid_classifications,
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

        # Build cache key based on filter
        cache_key = f'{CACHE_KEY_TAXONOMY_TREE}:{classification or "all"}'

        # Try cache first
        tree = cache.get(cache_key)
        was_cached = True

        if tree is None:
            was_cached = False
            tree = build_taxonomy_tree(classification)
            try:
                cache.set(cache_key, tree, CACHE_TIMEOUT)
            except Exception as e:
                logger.warning(f'Failed to cache taxonomy tree: {e}')

        return Response({
            'status': 'success',
            'data': tree,
            'cached': was_cached,
        }, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_description='Create a new taxonomy entry (Admin only).',
        request_body=TaxonomyCreateSerializer,
        responses={
            201: TaxonomySerializer,
            400: 'Validation error',
            403: 'Admin access required',
        }
    )
    def post(self, request: Request) -> Response:
        """Create a new taxonomy entry (admin only)."""
        # RBAC middleware enforces admin role
        serializer = TaxonomyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        taxonomy = serializer.save()

        # Invalidate cache after mutation
        self._invalidate_taxonomy_cache()

        return Response(
            TaxonomySerializer(taxonomy).data,
            status=status.HTTP_201_CREATED
        )

    def _invalidate_taxonomy_cache(self):
        """Invalidate all taxonomy tree cache entries."""
        try:
            from django_redis import get_redis_connection
            redis = get_redis_connection('default')
            pattern = f'{CACHE_KEY_TAXONOMY_TREE}:*'
            keys = redis.scan_iter(match=pattern)
            for key in keys:
                redis.delete(key)
            logger.info('Taxonomy tree cache invalidated')
        except Exception as e:
            logger.warning(f'Cache invalidation error: {e}')


class TaxonomyDetailView(APIView):
    """
    DELETE /api/v1/taxonomy/<id>/

    Delete a taxonomy entry (admin only).
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description='Delete a taxonomy entry (Admin only).',
        responses={
            204: 'Deleted successfully',
            404: 'Taxonomy entry not found',
            403: 'Admin access required',
        }
    )
    def delete(self, request: Request, pk: str) -> Response:
        """Delete a taxonomy entry."""
        try:
            taxonomy = Taxonomy.objects.get(id=pk)
            taxonomy.delete()

            # Invalidate cache
            TaxonomyListView()._invalidate_taxonomy_cache()

            return Response({
                'status': 'success',
                'message': 'Taxonomy entry deleted.',
            }, status=status.HTTP_200_OK)
        except Taxonomy.DoesNotExist:
            return Response(
                {'status': 'error', 'error': 'Taxonomy entry not found.'},
                status=status.HTTP_404_NOT_FOUND
            )


class TaxonomyFlatListView(APIView):
    """
    GET /api/v1/taxonomy/flat/

    Return flat list of taxonomy entries for dropdown population.
    Supports filtering by classification and industry_type.
    """
    permission_classes = [permissions.AllowAny]

    @swagger_auto_schema(
        operation_description='Get flat list of taxonomy entries.',
        manual_parameters=[
            openapi.Parameter(
                'classification',
                openapi.IN_QUERY,
                description='Filter by classification',
                type=openapi.TYPE_STRING,
                required=False,
            ),
            openapi.Parameter(
                'industry_type',
                openapi.IN_QUERY,
                description='Filter by industry type',
                type=openapi.TYPE_STRING,
                required=False,
            ),
        ],
        responses={
            200: TaxonomySerializer(many=True),
        }
    )
    def get(self, request: Request) -> Response:
        """Return flat list of taxonomy entries."""
        queryset = Taxonomy.objects.all()

        classification = request.query_params.get('classification')
        if classification:
            queryset = queryset.filter(classification=classification.upper())

        industry_type = request.query_params.get('industry_type')
        if industry_type:
            queryset = queryset.filter(industry_type__icontains=industry_type)

        serializer = TaxonomySerializer(queryset, many=True)
        return Response({
            'status': 'success',
            'data': serializer.data,
        }, status=status.HTTP_200_OK)
