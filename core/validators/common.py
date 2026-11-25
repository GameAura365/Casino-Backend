"""
Validation Utilities.
"""
import re
from decimal import Decimal
from django.core.exceptions import ValidationError


def validate_indian_phone(value: str) -> None:
    """Validates 10-digit Indian phone numbers (starting with 6-9)."""
    if not value:
        raise ValidationError("Phone number cannot be blank.")
    cleaned = re.sub(r'\D', '', str(value))
    if cleaned.startswith('91') and len(cleaned) == 12:
        cleaned = cleaned[2:]
    if len(cleaned) != 10 or not re.match(r'^[6-9]\d{9}$', cleaned):
        raise ValidationError("Invalid mobile number. Must be a valid 10-digit Indian mobile number starting with 6-9.")


def validate_coin_amount(value: Decimal) -> None:
    """Validates positive whole coin amounts."""
    try:
        val = Decimal(str(value))
    except Exception:
        raise ValidationError("Invalid coin amount format.")
    if val <= 0:
        raise ValidationError("Coin amount must be greater than zero.")
    if val != val.to_integral_value():
        raise ValidationError("Coin amount must be a whole integer.")

