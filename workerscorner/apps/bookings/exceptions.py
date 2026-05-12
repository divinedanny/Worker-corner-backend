"""
Custom exceptions for the Bookings app.

Provides domain-specific exceptions for state machine errors,
permission failures, and booking validation issues.
"""


class BookingError(Exception):
    """Base exception for booking-related errors."""
    pass


class InvalidTransitionError(BookingError):
    """Raised when an invalid state machine transition is attempted."""
    pass


class PermissionError(BookingError):
    """Raised when a user attempts an action they are not authorized for."""
    pass


class DebtBlockerError(BookingError):
    """Raised when a customer with outstanding balance tries to create a booking."""

    def __init__(self, message, debt_amount, settlement_url=None):
        super().__init__(message)
        self.debt_amount = debt_amount
        self.settlement_url = settlement_url or '/api/v1/payments/settle-debt'


class CancellationError(BookingError):
    """Raised when a cancellation operation fails."""
    pass


class PaymentRequiredError(BookingError):
    """Raised when a payment is required but not found."""
    pass
