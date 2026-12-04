"""
Dragon Tiger Bet Repository.
"""
from decimal import Decimal
from typing import Optional
from django.db.models import Sum, Count, Q
from apps.games.dragon_tiger.models import DragonTigerRound, DragonTigerBet
from apps.games.dragon_tiger.constants import DragonTigerWinStatus


class DragonTigerBetRepository:
    """Handles database queries for Player Dragon Tiger Bets."""

    @classmethod
    def create_bet(
        cls,
        user,
        round_obj: DragonTigerRound,
        selection: str,
        amount: Decimal,
        client_request_id: Optional[str] = None,
    ) -> DragonTigerBet:
        """Creates a pending bet record for user on specified round."""
        return DragonTigerBet.objects.create(
            user=user,
            round=round_obj,
            selection=selection,
            amount=amount,
            payout=Decimal('0.00'),
            win_status=DragonTigerWinStatus.PENDING,
            client_request_id=client_request_id,
        )

    @classmethod
    def get_bets_for_round(cls, round_obj: DragonTigerRound, lock: bool = False):
        """Fetches all bets placed on specified round, with optional lock."""
        qs = DragonTigerBet.objects.filter(round=round_obj)
        if lock:
            qs = qs.select_for_update()
        return qs.select_related('user')

    @classmethod
    def get_user_bets_for_round(cls, user, round_obj: DragonTigerRound):
        """Fetches user's bets for specified round."""
        return DragonTigerBet.objects.filter(user=user, round=round_obj).order_by('-created_at')

    @classmethod
    def get_user_history(cls, user, limit: int = 50):
        """Fetches user's bet history with round details."""
        return DragonTigerBet.objects.filter(user=user).select_related('round', 'round__room').order_by('-created_at')[:limit]

    @classmethod
    def get_top_winners(cls, limit: int = 10):
        """Aggregates top winners by total payout earned in Dragon Tiger."""
        return (
            DragonTigerBet.objects.filter(win_status=DragonTigerWinStatus.WIN)
            .values('user__id', 'user__username')
            .annotate(
                total_winnings=Sum('payout'),
                total_bets=Count('id')
            )
            .order_by('-total_winnings')[:limit]
        )

