"""
Health Check Endpoint for WorkersCorner.

Provides a comprehensive health check at /health/ for load balancer
monitoring and container orchestration systems (Kubernetes, ECS, etc.).

Checks:
- Database connectivity
- Redis connectivity
- PostGIS extension availability
- Celery worker availability

Returns 200 OK when healthy, 503 Service Unavailable when unhealthy.
"""

import logging

from django.conf import settings
from django.core.cache import cache
from django.db import connection, OperationalError
from django.http import JsonResponse

logger = logging.getLogger(__name__)


def health_check(request):
    """
    Comprehensive health check endpoint.

    Returns JSON with status of all dependent services.
    HTTP 200 when all critical checks pass, 503 when any fail.
    """
    status = {'status': 'healthy', 'checks': {}}
    healthy = True

    # ── Database check ──────────────────────────────────────────────────
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        status['checks']['database'] = 'ok'
    except OperationalError as e:
        status['checks']['database'] = f'error: {str(e)}'
        healthy = False
        logger.error(f"Health check: database error - {e}")
    except Exception as e:
        status['checks']['database'] = f'error: {str(e)}'
        healthy = False
        logger.error(f"Health check: unexpected database error - {e}")

    # ── Redis check ─────────────────────────────────────────────────────
    try:
        cache_backend = settings.CACHES.get('default', {})
        backend = cache_backend.get('BACKEND', '')

        if 'redis' in backend.lower():
            import redis

            redis_url = settings.REDIS_URL
            r = redis.from_url(redis_url, socket_connect_timeout=5, socket_timeout=5)
            r.ping()
            status['checks']['redis'] = 'ok'
        else:
            # Non-redis cache - just try to use Django cache
            cache.set('health_check', 'ok', timeout=10)
            val = cache.get('health_check')
            if val == 'ok':
                status['checks']['redis'] = 'ok'
            else:
                status['checks']['redis'] = 'error: cache value mismatch'
                healthy = False
    except ImportError:
        status['checks']['redis'] = 'error: redis package not installed'
        healthy = False
    except Exception as e:
        status['checks']['redis'] = f'error: {str(e)}'
        healthy = False
        logger.error(f"Health check: redis error - {e}")

    # ── PostGIS check ───────────────────────────────────────────────────
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT PostGIS_Version()")
            version = cursor.fetchone()
            if version and version[0]:
                status['checks']['postgis'] = 'ok'
            else:
                status['checks']['postgis'] = 'error: PostGIS not available'
                healthy = False
    except Exception as e:
        status['checks']['postgis'] = f'error: {str(e)}'
        healthy = False
        logger.error(f"Health check: postgis error - {e}")

    # ── Celery check ────────────────────────────────────────────────────
    try:
        from celery import current_app

        inspector = current_app.control.inspect(timeout=5)
        active = inspector.active()

        if active is not None:
            worker_count = len(active)
            status['checks']['celery'] = f'ok ({worker_count} workers)'
        else:
            status['checks']['celery'] = 'warning: no workers detected'
            # Celery workers being down is a warning, not a critical failure
    except Exception as e:
        status['checks']['celery'] = f'error: {str(e)}'
        # Celery check failure is non-critical for basic operation
        logger.warning(f"Health check: celery error - {e}")

    # ── Response ────────────────────────────────────────────────────────
    if not healthy:
        status['status'] = 'unhealthy'
        logger.error(f"Health check failed: {status['checks']}")
        return JsonResponse(status, status=503)

    return JsonResponse(status)
