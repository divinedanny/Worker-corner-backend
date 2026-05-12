"""
Geospatial utilities for the Services app.

Provides PostGIS-based spatial queries for service search, distance
calculations, and location-based filtering with optimized indexing.
"""

import hashlib
import logging
from typing import Dict, Optional

from django.conf import settings
from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.core.cache import cache

from apps.users.models import VettingStatus

from .models import Service

logger = logging.getLogger(__name__)


def create_point(lat: float, lng: float) -> Point:
    """
    Create a PostGIS Point from lat/lng with SRID 4326 (WGS84).

    Args:
        lat: Latitude (-90 to 90)
        lng: Longitude (-180 to 180)

    Returns:
        Point instance with srid=4326
    """
    return Point(float(lng), float(lat), srid=4326)


def build_search_cache_key(params: Dict) -> str:
    """
    Build a deterministic cache key from search parameters.

    Args:
        params: Dictionary of search parameters.

    Returns:
        Cache key string for Redis.
    """
    # Sort keys for determinism
    key_parts = []
    for key in sorted(params.keys()):
        value = params[key]
        if value is not None:
            key_parts.append(f'{key}={value}')
    raw_key = '|'.join(key_parts)
    hashed = hashlib.md5(raw_key.encode()).hexdigest()
    return f'service_search:{hashed}'


def get_services_within_radius(
    center_point: Point,
    radius_km: float = 10,
    filters: Optional[Dict] = None,
    sort_by: str = 'distance',
) -> Service:
    """
    Query services within radius using PostGIS ST_DWithin with geography=true.

    This uses the geography-aware distance calculation for accurate km distances
    regardless of latitude. The spatial index on the PointField ensures fast lookups.

    Args:
        center_point: PostGIS Point (SRID 4326) representing customer's location.
        radius_km: Search radius in kilometers (default 10).
        filters: Optional dict with keys:
            - industry: Filter by industry type string
            - classification: PRIMARY, SECONDARY, or TERTIARY
            - profession_skill: Filter by specific skill/profession
            - price_type: HOURLY, DAILY, WEEKLY, MONTHLY
            - min_rate: Minimum rate (Decimal/float)
            - max_rate: Maximum rate (Decimal/float)
        sort_by: Sort order - 'distance' (default), 'rating', 'price_asc', 'price_desc'

    Returns:
        QuerySet of Service objects annotated with distance.
    """
    # Base queryset: only active services from APPROVED owners
    # CRITICAL: Never show unapproved providers/individuals
    queryset = Service.objects.filter(
        is_active=True,
        owner__vetting_status=VettingStatus.APPROVED,
    ).select_related(
        'owner', 'taxonomy'
    )

    # Use ST_DWithin with geography for accurate km distance
    # The D(km=radius) converts to a geography-aware distance lookup
    queryset = queryset.filter(
        owner__location__dwithin=(center_point, D(km=radius_km))
    ).annotate(
        distance=Distance('owner__location', center_point)
    )

    # Apply optional filters
    if filters:
        queryset = apply_filters(queryset, filters)

    # Apply sorting
    queryset = apply_sorting(queryset, sort_by)

    return queryset


def apply_filters(queryset, filters: Dict):
    """
    Apply optional filters to the service queryset.

    Args:
        queryset: Django QuerySet of Service objects.
        filters: Dict with optional filter keys.

    Returns:
        Filtered QuerySet.
    """
    if filters.get('industry'):
        queryset = queryset.filter(
            taxonomy__industry_type__iexact=filters['industry']
        )

    if filters.get('classification'):
        queryset = queryset.filter(
            taxonomy__classification=filters['classification'].upper()
        )

    if filters.get('profession_skill'):
        queryset = queryset.filter(
            taxonomy__profession_skill__iexact=filters['profession_skill']
        )

    if filters.get('price_type'):
        queryset = queryset.filter(price_type=filters['price_type'].upper())

    if filters.get('min_rate'):
        queryset = queryset.filter(rate__gte=filters['min_rate'])

    if filters.get('max_rate'):
        queryset = queryset.filter(rate__lte=filters['max_rate'])

    return queryset


def apply_sorting(queryset, sort_by: str):
    """
    Apply sorting to the service queryset.

    Args:
        queryset: Django QuerySet of Service objects.
        sort_by: Sort criteria string.

    Returns:
        Sorted QuerySet.
    """
    sort_mapping = {
        'distance': 'distance',
        'rating': '-owner__reviews_received__rating',  # Annotated via aggregation
        'price_asc': 'rate',
        'price_desc': '-rate',
    }

    sort_field = sort_mapping.get(sort_by, 'distance')

    if sort_by == 'rating':
        from django.db.models import Avg
        queryset = queryset.annotate(
            avg_rating=Avg('owner__reviews_received__rating')
        ).order_by('-avg_rating', 'distance')
    else:
        queryset = queryset.order_by(sort_field)

    return queryset


def get_cached_search_results(cache_key: str):
    """
    Retrieve cached search results if available.

    Args:
        cache_key: Redis cache key.

    Returns:
        Cached data or None.
    """
    try:
        return cache.get(cache_key)
    except Exception as e:
        logger.warning(f'Cache read error: {e}')
        return None


def cache_search_results(cache_key: str, data: Dict, ttl: Optional[int] = None):
    """
    Cache search results with configurable TTL.

    Args:
        cache_key: Redis cache key.
        data: Data to cache (must be JSON-serializable).
        ttl: Time-to-live in seconds (default from settings).
    """
    if ttl is None:
        ttl = getattr(settings, 'CACHE_SERVICE_SEARCH_TTL', 300)  # 5 minutes default

    try:
        cache.set(cache_key, data, timeout=ttl)
    except Exception as e:
        logger.warning(f'Cache write error: {e}')


def invalidate_search_cache():
    """
    Invalidate all service search result caches.
    Called when services are created, updated, or deleted.
    """
    try:
        # Django Redis cache doesn't have delete_pattern by default
        # Use the low-level client if available
        from django_redis import get_redis_connection
        redis = get_redis_connection('default')
        pattern = 'service_search:*'
        keys = redis.scan_iter(match=pattern)
        for key in keys:
            redis.delete(key)
        logger.info('Service search cache invalidated')
    except Exception as e:
        logger.warning(f'Cache invalidation error: {e}')


def get_user_services(user) -> Service:
    """
    Get all services for a user.

    For providers, also includes their linked individuals' services.

    Args:
        user: User instance.

    Returns:
        QuerySet of Service objects.
    """
    from apps.users.models import UserRole

    if user.role == UserRole.PROVIDER:
        # Provider sees their own services + their individuals' services
        from django.db.models import Q
        individual_ids = user.linked_individuals.values_list('id', flat=True)
        return Service.objects.filter(
            Q(owner=user) | Q(owner__id__in=individual_ids)
        ).select_related('owner', 'taxonomy').order_by('-created_at')

    return Service.objects.filter(
        owner=user
    ).select_related('owner', 'taxonomy').order_by('-created_at')


def has_active_bookings(service) -> bool:
    """
    Check if a service has active (non-cancelled, non-finalized) bookings.

    Args:
        service: Service instance.

    Returns:
        True if there are active bookings.
    """
    from apps.bookings.models import Booking, BookingStatus

    active_statuses = [
        BookingStatus.PENDING_ACCEPTANCE,
        BookingStatus.ACCEPTED_AWAITING_PAYMENT,
        BookingStatus.PAID,
        BookingStatus.ON_THE_MOVE,
        BookingStatus.ARRIVED,
        BookingStatus.COMPLETED_WORKER,
        BookingStatus.COMPLETED_CUSTOMER,
    ]

    return Booking.objects.filter(
        service=service,
        status__in=active_statuses,
    ).exists()
