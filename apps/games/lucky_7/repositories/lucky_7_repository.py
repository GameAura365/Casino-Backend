"""
Lucky 7 Repository Layer.
"""
from typing import Optional
from django.db.models import QuerySet
from ..models import Lucky7Bet
from ..constants import Lucky7WinStatus


class Lucky7Repository:
    """Encapsulates all database operations for Lucky 7 bets."""

    @staticmethod
    def get_by_bet_id(bet_id: str, user=None) -> Optional[Lucky7Bet]:
        qs = Lucky7Bet.objects.filter(bet_id=bet_id)
        if user is not None:
            qs = qs.filter(user=user)
        return qs.first()

    @staticmethod
    def has_pending_bet(user) -> bool:
        return Lucky7Bet.objects.filter(user=user, win_status=Lucky7WinStatus.PENDING).exists()

    @staticmethod
    def create_bet(**kwargs) -> Lucky7Bet:
        return Lucky7Bet.objects.create(**kwargs)

    @staticmethod
    def get_user_history(user, limit: int = 30) -> QuerySet[Lucky7Bet]:
        return Lucky7Bet.objects.filter(user=user).order_by('-created_at')[:limit]

