"""
Data Formatting Utilities.
"""
import re


def format_phone_number(phone: str) -> str:
    """Normalizes phone numbers to a clean 10-digit Indian mobile format."""
    if not phone:
        return ""
    digits = re.sub(r'\D', '', str(phone))
    if len(digits) > 10 and digits.startswith('91'):
        return digits[-10:]
    return digits[:10]

