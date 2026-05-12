"""
Debt Blocker Middleware for WorkersCorner.

Blocks booking creation if customer has outstanding financial obligations.
Applied BEFORE booking creation on POST /api/v1/bookings/.

Also provides a secondary layer of protection beyond serializer validation
by intercepting the request at the middleware level.
"""

import logging

from django.http import JsonResponse

logger = logging.getLogger(__name__)


class DebtBlockerMiddleware:
    """
    Block booking creation if customer has outstanding financial obligations.

    Applied BEFORE booking creation. Returns 403 with debt details
    if user has outstanding_balance > 0.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        """
        Intercept booking creation requests to check for outstanding debt.

        Matches POST requests to /api/v1/bookings/ (with optional trailing slash).
        """
        if self._is_booking_create_request(request):
            block_response = self._check_debt(request)
            if block_response:
                return block_response

        return self.get_response(request)

    def _is_booking_create_request(self, request) -> bool:
        """Check if this is a booking creation request."""
        path = request.path
        return (
            request.method == 'POST'
            and path.rstrip('/').endswith('/api/v1/bookings')
        )

    def _check_debt(self, request):
        """
        Check if the authenticated user has outstanding balance.

        Returns JsonResponse with 403 if debt exists, None otherwise.
        """
        user = getattr(request, 'user', None)

        # Only check authenticated customers
        if not user or not user.is_authenticated:
            return None

        # Only check customers (not workers or admins)
        if getattr(user, 'role', None) not in ('CUSTOMER',):
            return None

        outstanding_balance = getattr(user, 'outstanding_balance', Decimal('0.00'))

        if outstanding_balance > 0:
            logger.info(
                f"DebtBlocker: Blocked booking creation for user {user.id} "
                f"with outstanding balance ${outstanding_balance}"
            )
            return JsonResponse({
                'status': 'error',
                'error': {
                    'code': 'OUTSTANDING_OBLIGATION',
                    'message': (
                        'You have an outstanding balance that must be paid '
                        'before creating a new booking.'
                    ),
                    'debt_amount': str(outstanding_balance),
                    'settlement_url': '/api/v1/payments/settle-debt',
                }
            }, status=403)

        return None
