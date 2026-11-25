"""
Domain Exceptions for Gaming Backend Architecture.
Inherits from rest_framework.exceptions.APIException so DRF natively handles all
domain validation and rule errors with appropriate HTTP status codes (never 500).
"""
from rest_framework.exceptions import APIException
from rest_framework import status


class DomainException(APIException):
    """Base domain exception."""
    default_message = "A domain error occurred."
    default_status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, message=None, errors=None, status_code=None):
        self.status_code = status_code or self.default_status_code
        self.message = message or self.default_message
        self.errors = errors or {}
        self.detail = self.message
        super().__init__(detail=self.message, code=self.status_code)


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

