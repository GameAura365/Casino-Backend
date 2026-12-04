"""
Shared Game Config Guard.
Enforces Admin-configured Game.is_active/status and min_entry_coins/max_entry_coins
across all casino game bet/entry workflows.
"""
from decimal import Decimal
from core.exceptions import ValidationException
from apps.games.models import Game


class GameConfigGuard:
    """Validates that a game is active and the bet amount is within admin-configured limits."""

    @staticmethod
    def validate_game_active(slug: str) -> None:
        game = Game.objects.filter(slug=slug).first()
        if not game:
            return
        if not game.is_active or game.status != Game.Status.ACTIVE:
            raise ValidationException(
                message=f"{game.title} is currently inactive or disabled by Casino Manager."
            )

    @classmethod
    def validate_game_bet(cls, slug: str, bet_amount) -> None:
        game = Game.objects.filter(slug=slug).first()
        if not game:
            return

        if not game.is_active or game.status != Game.Status.ACTIVE:
            raise ValidationException(
                message=f"{game.title} is currently inactive or disabled by Casino Manager."
            )

        amount = Decimal(str(bet_amount))
        if amount < game.min_entry_coins or amount > game.max_entry_coins:
            raise ValidationException(
                message=(
                    f"Bet amount for {game.title} must be between "
                    f"{game.min_entry_coins} and {game.max_entry_coins} coins."
                )
            )

