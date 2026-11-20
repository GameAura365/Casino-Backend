"""
Utility functions for accounts, authentication, temporary passwords,
and standardized API responses.
"""
import secrets
import string
from django.conf import settings
from rest_framework.response import Response
from rest_framework import status


def generate_temporary_password(length: int = 12) -> str:
    """
    Generates a secure, cryptographically random temporary password.
    Guarantees:
    - At least 1 uppercase letter
    - At least 1 lowercase letter
    - At least 1 numeric digit
    - At least 1 special symbol
    - Minimum length of 8 (default 12)
    """
    length = max(length, 8)
    uppercase = string.ascii_uppercase
    lowercase = string.ascii_lowercase
    digits = string.digits
    symbols = "!@#$%^&*_-+"

    # Guarantee at least one character from each required category
    password_chars = [
        secrets.choice(uppercase),
        secrets.choice(lowercase),
        secrets.choice(digits),
        secrets.choice(symbols),
    ]

    all_chars = uppercase + lowercase + digits + symbols
    for _ in range(length - len(password_chars)):
        password_chars.append(secrets.choice(all_chars))

    # Shuffle to ensure unpredictable character order
    shuffled = list(password_chars)
    secrets.SystemRandom().shuffle(shuffled)
    return "".join(shuffled)


def standard_response(
    success: bool,
    message: str,
    data: dict = None,
    errors: dict = None,
    status_code: int = status.HTTP_200_OK,
    headers: dict = None
) -> Response:
    """
    Consistent JSON response envelope across all endpoints:
    {
        "success": true / false,
        "message": "Human readable message",
        "data": { ... }
    }
    """
    payload = {
        "success": bool(success),
        "message": str(message),
        "data": data if data is not None else {}
    }
    if errors is not None:
        payload["errors"] = errors
    return Response(payload, status=status_code, headers=headers)
