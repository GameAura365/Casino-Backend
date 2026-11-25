"""
Cryptographic & ID Generation Utilities.
"""
import secrets
import string
import time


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

    password_chars = [
        secrets.choice(uppercase),
        secrets.choice(lowercase),
        secrets.choice(digits),
        secrets.choice(symbols),
    ]

    all_chars = uppercase + lowercase + digits + symbols
    for _ in range(length - len(password_chars)):
        password_chars.append(secrets.choice(all_chars))

    shuffled = list(password_chars)
    secrets.SystemRandom().shuffle(shuffled)
    return "".join(shuffled)


def generate_reference_id(prefix: str = "REF") -> str:
    """Generates an alphanumeric reference ID with timestamp and entropy."""
    epoch_ms = int(time.time() * 1000)
    entropy = secrets.token_hex(4).upper()
    return f"{prefix}-{epoch_ms}-{entropy}"

