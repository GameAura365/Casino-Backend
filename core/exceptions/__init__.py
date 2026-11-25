"""
Core Exceptions Package.
"""
from .base import (
    DomainException,
    InsufficientBalanceException,
    WalletFrozenException,
    EntityNotFoundException,
    ValidationException,
    PermissionDeniedException,
)
from .handlers import custom_exception_handler

__all__ = [
    'DomainException',
    'InsufficientBalanceException',
    'WalletFrozenException',
    'EntityNotFoundException',
    'ValidationException',
    'PermissionDeniedException',
    'custom_exception_handler',
]

