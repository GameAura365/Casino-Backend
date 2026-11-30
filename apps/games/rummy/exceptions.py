"""
Domain Exceptions for Real Money Rummy.
Mapped cleanly to structured HTTP responses in views/exception handler.
"""
from rest_framework import status


class RummyDomainError(Exception):
    """Base domain exception for Rummy operations."""
    default_code = 'RUMMY_ERROR'
    http_status = status.HTTP_400_BAD_REQUEST

    def __init__(self, message: str, code: str = None, extra: dict = None):
        super().__init__(message)
        self.message = message
        self.code = code or self.default_code
        self.extra = extra or {}


class RoomNotFoundError(RummyDomainError):
    default_code = 'ROOM_NOT_FOUND'
    http_status = status.HTTP_404_NOT_FOUND


class GameNotFoundError(RummyDomainError):
    default_code = 'GAME_NOT_FOUND'
    http_status = status.HTTP_404_NOT_FOUND


class RoomFullError(RummyDomainError):
    default_code = 'ROOM_FULL'
    http_status = status.HTTP_409_CONFLICT


class InvalidBetError(RummyDomainError):
    default_code = 'INVALID_BET'
    http_status = status.HTTP_400_BAD_REQUEST


class InsufficientWalletBalanceError(RummyDomainError):
    default_code = 'INSUFFICIENT_BALANCE'
    http_status = status.HTTP_402_PAYMENT_REQUIRED


class InvalidGameStateError(RummyDomainError):
    default_code = 'INVALID_GAME_STATE'
    http_status = status.HTTP_409_CONFLICT


class NotPlayerTurnError(RummyDomainError):
    default_code = 'NOT_YOUR_TURN'
    http_status = status.HTTP_403_FORBIDDEN


class ForbiddenGameAccessError(RummyDomainError):
    default_code = 'FORBIDDEN_GAME_ACCESS'
    http_status = status.HTTP_403_FORBIDDEN


class InvalidCardActionError(RummyDomainError):
    default_code = 'INVALID_CARD_ACTION'
    http_status = status.HTTP_400_BAD_REQUEST


class InvalidDeclarationError(RummyDomainError):
    default_code = 'INVALID_DECLARATION'
    http_status = status.HTTP_400_BAD_REQUEST


class DuplicateActionError(RummyDomainError):
    default_code = 'DUPLICATE_ACTION'
    http_status = status.HTTP_409_CONFLICT

