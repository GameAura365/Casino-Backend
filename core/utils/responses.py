"""
Standardized API Response Envelopes.
Resilient to both positional and keyword argument variations across views.
"""
from rest_framework import status
from rest_framework.response import Response


def standard_response(
    data=None,
    message: str = "",
    success: bool = True,
    errors=None,
    status_code: int = status.HTTP_200_OK,
    headers: dict = None,
    **kwargs
) -> Response:
    """
    Consistent JSON response envelope across all endpoints:
    {
        "success": true / false,
        "message": "Human readable message",
        "data": { ... },
        "errors": { ... }
    }
    """
    # Handle callers passing (success: bool, message: str, data) positionally
    if isinstance(data, bool):
        actual_success = data
        actual_message = str(message)
        actual_data = kwargs.get('data') or (errors if isinstance(errors, (dict, list)) else None)
        actual_errors = kwargs.get('errors')
    else:
        actual_success = bool(kwargs.get('success', success))
        actual_message = str(message or kwargs.get('message', ''))
        actual_data = data if data is not None else kwargs.get('data')
        actual_errors = errors if errors is not None else kwargs.get('errors')

    payload = {
        "success": actual_success,
        "message": actual_message,
    }

    if actual_data is not None:
        payload["data"] = actual_data

    if actual_errors is not None:
        payload["errors"] = actual_errors
    elif not actual_success and actual_data is None:
        payload["errors"] = {"detail": actual_message}

    return Response(payload, status=status_code, headers=headers)
