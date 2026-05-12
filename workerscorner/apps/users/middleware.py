"""
Role-Based Access Control (RBAC) Middleware for WorkersCorner.

Enforces strict access control based on:
- User role from JWT payload
- Vetting status (must be APPROVED for mutation endpoints)
- Profile completion (must be True except for profile/auth endpoints)
- Endpoint-specific role requirements
"""

import logging
from typing import Callable, List, Optional, Set

from django.conf import settings
from django.http import JsonResponse

logger = logging.getLogger(__name__)

# Paths that are exempt from RBAC checks
PUBLIC_PATHS: Set[str] = {
    '/api/v1/auth/register/',
    '/api/v1/auth/login/',
    '/api/v1/auth/forgot-password/',
    '/api/v1/auth/reset-password/',
    '/api/v1/auth/refresh/',
    '/admin/',
    '/swagger.json',
    '/swagger.yaml',
    '/redoc/',
    '/',
}

# Paths exempt from profile_complete check
PROFILE_EXEMPT_PATHS: Set[str] = {
    '/api/v1/auth/',
    '/api/v1/users/me/',
    '/api/v1/users/me/update/',
    '/api/v1/users/profile/complete/',
    '/api/v1/users/profile/documents/',
    '/api/v1/users/providers/available/',
    '/api/v1/users/select-provider/',
    '/api/v1/users/notifications/',
    '/api/v1/users/relocate/',
    '/api/v1/notifications/',  # Alternative mount
}

# Role-protected path prefixes
ROLE_PROTECTED_PATHS = {
    '/api/v1/vetting/providers/pending': ['ADMIN'],
    '/api/v1/vetting/providers/': ['ADMIN'],
    '/api/v1/vetting/relocations/': ['ADMIN'],
    '/api/v1/vetting/individuals/pending': ['PROVIDER'],
    '/api/v1/vetting/individuals/': ['PROVIDER'],
    '/api/v1/taxonomy/': ['ADMIN'],  # POST/DELETE only
}

# HTTP methods considered mutations
MUTATION_METHODS: Set[str] = {'POST', 'PUT', 'PATCH', 'DELETE'}


def is_path_exempt(path: str, exempt_paths: Set[str]) -> bool:
    """Check if a path starts with any of the exempt path prefixes."""
    for exempt in exempt_paths:
        if path.startswith(exempt):
            return True
    return False


class RBACMiddleware:
    """
    Middleware that enforces role-based access control on every request.

    Rules enforced:
    1. Public paths are always allowed (registration, login, docs).
    2. Authentication is required for all other paths (handled by DRF).
    3. Mutation endpoints require vetting_status == 'APPROVED'.
    4. Endpoints require profile_complete == True (except profile/auth paths).
    5. Admin-only endpoints reject non-admin users.
    6. Provider-only endpoints reject non-provider users.
    """

    def __init__(self, get_response: Callable):
        self.get_response = get_response

    def __call__(self, request):
        """Process each request through RBAC checks."""
        response = self._process_rbac(request)
        if response is not None:
            return response
        return self.get_response(request)

    def _process_rbac(self, request) -> Optional[JsonResponse]:
        """
        Execute RBAC validation rules.

        Returns a JsonResponse if access is denied, None if allowed.
        """
        path = request.path
        method = request.method

        # Rule 1: Skip public paths
        if is_path_exempt(path, PUBLIC_PATHS):
            return None

        # Rule 2: API paths only - skip non-API paths
        if not path.startswith('/api/'):
            return None

        # Extract user info from request (set by JWT auth)
        user = getattr(request, 'user', None)
        token_claims = getattr(user, 'token_claims', None) if user else None

        # If user is not authenticated via JWT, skip RBAC (DRF handles auth)
        if not user or not user.is_authenticated or not token_claims:
            return None

        role = token_claims.get('role')
        vetting_status = token_claims.get('vetting_status')
        profile_complete = token_claims.get('profile_complete')

        # Rule 3: Profile completion check (except exempt paths)
        # Also exempt GET requests to available providers and notification endpoints
        is_get_exempt = method == 'GET' and (
            'providers/available' in path or
            'notifications' in path or
            'unread-count' in path
        )

        if not profile_complete and not is_path_exempt(path, PROFILE_EXEMPT_PATHS) and not is_get_exempt:
            if method in MUTATION_METHODS or method == 'GET':
                logger.warning(
                    f"Profile incomplete blocked: user={user.id}, path={path}, method={method}"
                )
                return JsonResponse(
                    {
                        'error': 'Profile incomplete',
                        'detail': 'Please complete your profile before accessing this resource.',
                        'code': 'profile_incomplete',
                    },
                    status=403
                )

        # Rule 4: Vetting status check for mutation endpoints
        if method in MUTATION_METHODS and vetting_status != 'APPROVED':
            # Allow vetting submission endpoints even if not approved
            if not path.startswith('/api/v1/vetting/'):
                # Allow profile completion, provider selection, and relocation
                if is_path_exempt(path, PROFILE_EXEMPT_PATHS):
                    pass  # Allow these paths
                else:
                    logger.warning(
                        f"Vetting blocked mutation: user={user.id}, path={path}, "
                        f"vetting={vetting_status}"
                    )
                    return JsonResponse(
                        {
                            'error': 'Vetting required',
                            'detail': f'Your account status is {vetting_status}. '
                                      'Approval is required for this action.',
                            'code': 'vetting_required',
                        },
                        status=403
                    )

        # Rule 5: Admin-only endpoints
        if path.startswith('/api/v1/vetting/providers/pending') and role != 'ADMIN':
            return JsonResponse(
                {
                    'error': 'Admin access required',
                    'detail': 'This endpoint is restricted to administrators.',
                    'code': 'admin_required',
                },
                status=403
            )

        if path.startswith('/api/v1/vetting/providers/') and 'decision' in path and role != 'ADMIN':
            return JsonResponse(
                {
                    'error': 'Admin access required',
                    'detail': 'This endpoint is restricted to administrators.',
                    'code': 'admin_required',
                },
                status=403
            )

        if path.startswith('/api/v1/vetting/relocations/') and role != 'ADMIN':
            return JsonResponse(
                {
                    'error': 'Admin access required',
                    'detail': 'This endpoint is restricted to administrators.',
                    'code': 'admin_required',
                },
                status=403
            )

        # Rule 6: Provider-only endpoints
        if path.startswith('/api/v1/vetting/individuals/pending') and role not in ('PROVIDER', 'ADMIN'):
            return JsonResponse(
                {
                    'error': 'Provider access required',
                    'detail': 'This endpoint is restricted to providers.',
                    'code': 'provider_required',
                },
                status=403
            )

        if path.startswith('/api/v1/vetting/individuals/') and 'decision' in path:
            if role not in ('PROVIDER', 'ADMIN'):
                return JsonResponse(
                    {
                        'error': 'Provider access required',
                        'detail': 'This endpoint is restricted to providers.',
                        'code': 'provider_required',
                    },
                    status=403
                )

        # Attach enriched user info to request for views
        request.wc_role = role
        request.wc_vetting_status = vetting_status
        request.wc_profile_complete = profile_complete
        request.wc_classification = token_claims.get('classification')
        request.wc_provider_id = token_claims.get('provider_id')

        return None
