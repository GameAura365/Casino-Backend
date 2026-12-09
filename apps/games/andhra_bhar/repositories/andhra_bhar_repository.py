"""
Andhra Bhar Repository.
Handles all database operations for Andhra Bhar game rounds.
"""
from decimal import Decimal
from typing import Optional
from django.utils import timezone
from ..models.andhra_bhar_models import AndhraBharGameRound
from ..constants import GameRoundStatus


class AndhraBharRepository:
    """Database query layer for Andhra Bhar."""

    @classmethod
    def create_game(
        cls,
        user,
        game_id: str,
        selection: str,
        bet_amount: Decimal,
        countdown_seconds: int = 10,
        joker_card: Optional[dict] = None,
        live_round=None
    ) -> AndhraBharGameRound:
        """Creates a new game round record in STARTED status."""
        return AndhraBharGameRound.objects.create(
            user=user,
            game_id=game_id,
            selected_side=selection,
            bet_amount=bet_amount,
            start_time=timezone.now(),
            countdown_seconds=countdown_seconds,
            game_status=GameRoundStatus.STARTED,
            result='PENDING',
            payout_amount=Decimal('0.00'),
            joker_card=joker_card or {},
            live_round=live_round,
        )

    @classmethod
    def get_by_game_id(cls, game_id: str, lock: bool = False) -> Optional[AndhraBharGameRound]:
        """Fetches a game round by game_id, optionally locking the row for updates."""
        qs = AndhraBharGameRound.objects
        if lock:
            qs = qs.select_for_update()
        return qs.filter(game_id=game_id).first()

    @classmethod
    def get_active_game_for_user(cls, user) -> Optional[AndhraBharGameRound]:
        """Fetches the latest active (STARTED or RUNNING) game round for user."""
        return AndhraBharGameRound.objects.filter(
            user=user,
            game_status__in=[GameRoundStatus.STARTED, GameRoundStatus.RUNNING]
        ).order_by('-created_at').first()

    @classmethod
    def complete_game(
        cls,
        game_round: AndhraBharGameRound,
        result: str,
        payout_amount: Decimal,
        winning_card: Optional[dict] = None,
        andhra_cards: Optional[list] = None,
        bhar_cards: Optional[list] = None
    ) -> AndhraBharGameRound:
        """Atomically marks game as COMPLETED with outcome and final payout."""
        game_round.result = result
        game_round.payout_amount = payout_amount
        game_round.game_status = GameRoundStatus.COMPLETED
        game_round.end_time = timezone.now()
        if winning_card is not None:
            game_round.winning_card = winning_card
        if andhra_cards is not None:
            game_round.andhra_cards = andhra_cards
        if bhar_cards is not None:
            game_round.bhar_cards = bhar_cards

        game_round.save(update_fields=[
            'result',
            'payout_amount',
            'game_status',
            'end_time',
            'winning_card',
            'andhra_cards',
            'bhar_cards',
            'updated_at'
        ])
        return game_round

    @classmethod
    def get_user_history(cls, user, limit: int = 50):
        """Fetches user game round history."""
        return AndhraBharGameRound.objects.filter(user=user).order_by('-created_at')[:limit]

