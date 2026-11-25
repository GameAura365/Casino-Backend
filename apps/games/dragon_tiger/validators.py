"""
Dragon Tiger Domain Validators.
"""
from decimal import Decimal
from core.exceptions import ValidationException
from .constants import DragonTigerSelection


def validate_bet_selection(selection: str) -> str:
    """Validate that bet selection is one of DRAGON, TIGER, or TIE."""
    if not selection or not isinstance(selection, str):
        raise ValidationException(message="Bet selection is required.")
    
    cleaned = selection.strip().upper()
    valid_choices = [c[0] for c in DragonTigerSelection.choices]
    if cleaned not in valid_choices:
        raise ValidationException(
            message=f"Invalid selection '{selection}'. Must be one of: {', '.join(valid_choices)}."
        )
    return cleaned


def validate_bet_amount(amount, min_bet: Decimal, max_bet: Decimal) -> Decimal:
    """Validate bet amount is within room boundaries and positive."""
    try:
        dec_amount = Decimal(str(amount))
    except Exception:
        raise ValidationException(message="Bet amount must be a valid decimal number.")

    if dec_amount <= Decimal('0.00'):
        raise ValidationException(message="Bet amount must be greater than zero.")

    if dec_amount < min_bet:
        raise ValidationException(message=f"Bet amount {dec_amount} is below minimum allowed bet {min_bet}.")

    if dec_amount > max_bet:
        raise ValidationException(message=f"Bet amount {dec_amount} exceeds maximum allowed bet {max_bet}.")

    return dec_amount

