"""
Core Constants Package.
"""
from .roles import UserRole, Role, AgentStatus
from .status import RequestStatus, TransactionStatus
from .coins import COIN_TO_INR_RATE, MINIMUM_COIN_PURCHASE, MAXIMUM_COIN_PURCHASE, DEFAULT_PLAYER_COINS

__all__ = [
    'UserRole',
    'Role',
    'AgentStatus',
    'RequestStatus',
    'TransactionStatus',
    'COIN_TO_INR_RATE',
    'MINIMUM_COIN_PURCHASE',
    'MAXIMUM_COIN_PURCHASE',
    'DEFAULT_PLAYER_COINS',
]
