"""
Domain Exceptions for Gaming Backend Architecture.
"""
from rest_framework import status


class DomainException(Exception):
    """Base domain exception."""
    default_message = "A domain error occurred."
    default_status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, message=None, errors=None, status_code=None):
        super().__init__(message or self.default_message)
        self.message = message or self.default_message
        self.errors = errors or {}
        self.status_code = status_code or self.default_status_code


class InsufficientBalanceException(DomainException):
    """Raised when an account lacks sufficient coins/balance for an operation."""
    default_message = "Insufficient wallet balance to perform this operation."
    default_status_code = status.HTTP_400_BAD_REQUEST


class WalletFrozenException(DomainException):
    """Raised when an operation targets a locked or frozen wallet."""
    default_message = "Wallet is currently locked or suspended."
    default_status_code = status.HTTP_403_FORBIDDEN


class EntityNotFoundException(DomainException):
    """Raised when a requested resource is not found."""
    default_message = "The requested entity was not found."
    default_status_code = status.HTTP_404_NOT_FOUND


class ValidationException(DomainException):
    """Raised when domain validation fails."""
    default_message = "Invalid input data."
    default_status_code = status.HTTP_400_BAD_REQUEST


class PermissionDeniedException(DomainException):
    """Raised when an action violates authorization policy."""
    default_message = "You do not have permission to perform this action."
    default_status_code = status.HTTP_403_FORBIDDEN

