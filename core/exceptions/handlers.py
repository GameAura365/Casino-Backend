"""
Global Exception Handler for Django REST Framework.
Standardizes all exceptions into uniform {success: false, message: ..., errors: ...} envelopes.
"""
import logging
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import status
from rest_framework.views import exception_handler
from rest_framework.exceptions import APIException

from .base import DomainException

logger = logging.getLogger(__name__)


def custom_exception_handler(exc, context):
    """
    Custom exception handler catching:
    - DomainException (business rule violations)
    - Django ValidationError / Http404 / PermissionDenied
    - Standard DRF exceptions (NotAuthenticated, AuthenticationFailed, etc.)
    - Unexpected errors (500)
    """
    from core.utils.responses import standard_response

    # 1. Handle DomainException
    if isinstance(exc, DomainException):
        return standard_response(
            success=False,
            message=exc.message,
            errors=exc.errors or {"detail": exc.message},
            status_code=exc.status_code
        )

    # 2. Handle Django built-in exceptions
    if isinstance(exc, DjangoValidationError):
        err = exc.message_dict if hasattr(exc, 'message_dict') else (exc.messages if hasattr(exc, 'messages') else str(exc))
        return standard_response(
            success=False,
            message="Validation error.",
            errors=err,
            status_code=status.HTTP_400_BAD_REQUEST
        )

    if isinstance(exc, Http404):
        return standard_response(
            success=False,
            message="Resource not found.",
            status_code=status.HTTP_404_NOT_FOUND
        )

    if isinstance(exc, DjangoPermissionDenied):
        return standard_response(
            success=False,
            message=str(exc) or "Permission denied.",
            status_code=status.HTTP_403_FORBIDDEN
        )

    # 3. Handle Database Operational Errors (Connection exhaustion / quota / network drop)
    from django.db.utils import OperationalError
    if isinstance(exc, OperationalError):
        err_msg = str(exc)
        if "1226" in err_msg or "max_connections_per_hour" in err_msg:
            logger.error("[DatabaseResilience] Remote MySQL hourly connection limit reached: %s", err_msg)
            return standard_response(
                success=False,
                message="Database connection quota temporarily congested. Please retry in a moment.",
                errors={"code": "DB_QUOTA_EXCEEDED", "detail": "Connection limit reached"},
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                headers={"Retry-After": "60"},
            )
        elif "Can't connect to MySQL server" in err_msg or "Lost connection" in err_msg:
            logger.error("[DatabaseResilience] MySQL connection drop: %s", err_msg)
            return standard_response(
                success=False,
                message="Database connection temporarily interrupted. Retrying...",
                errors={"code": "DB_CONNECTION_LOST", "detail": "Connection lost"},
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                headers={"Retry-After": "10"},
            )

    # 4. Call standard DRF exception handler
    response = exception_handler(exc, context)
    if response is not None:
        message = "An error occurred."
        errors = response.data

        if isinstance(errors, dict):
            if 'detail' in errors:
                message = str(errors['detail'])
            elif len(errors) > 0:
                first_key = next(iter(errors))
                val = errors[first_key]
                message = f"{first_key}: {val[0]}" if isinstance(val, (list, tuple)) and val else str(val)

        return standard_response(
            success=False,
            message=message,
            errors=errors,
            status_code=response.status_code
        )

    # 4. Unhandled server error (500)
    logger.exception("Unhandled server exception: %s", exc)
    return standard_response(
        success=False,
        message="An unexpected server error occurred.",
        errors={"error": str(exc)},
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR
    )

