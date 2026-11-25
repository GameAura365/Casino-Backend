"""
Game Management Business Logic Service.
"""
from decimal import Decimal
from django.db import transaction
from core.exceptions import ValidationException
from apps.games.models import Game
from apps.games.repositories import GameRepository


class GameService:
    """Service handling Game domain actions."""

    @classmethod
    def get_all_games(cls, **kwargs):
        return GameRepository.get_all(**kwargs)

    @classmethod
    def get_active_games(cls, **kwargs):
        return GameRepository.get_active_playable(**kwargs)

    @classmethod
    def get_game_by_id_or_slug(cls, identifier):
        return GameRepository.get_by_id_or_slug(identifier)

    @classmethod
    @transaction.atomic
    def create_game(cls, data: dict) -> Game:
        game = Game(**data)
        game.full_clean()
        game.save()
        return game

    @classmethod
    @transaction.atomic
    def update_game(cls, game: Game, data: dict) -> Game:
        for field, value in data.items():
            if hasattr(game, field):
                setattr(game, field, value)
        game.full_clean()
        game.save()
        return game

    @classmethod
    @transaction.atomic
    def toggle_game_status(cls, game: Game, new_status: str = None, is_active: bool = None) -> Game:
        update_fields = ['updated_at']
        if new_status:
            status_upper = str(new_status).upper().strip()
            if status_upper not in Game.Status.values:
                raise ValidationException(message=f"Invalid status '{new_status}'.")
            game.status = status_upper
            update_fields.append('status')

        if is_active is not None:
            game.is_active = bool(is_active)
            update_fields.append('is_active')
        elif not new_status:
            game.is_active = not game.is_active
            game.status = Game.Status.ACTIVE if game.is_active else Game.Status.INACTIVE
            update_fields.extend(['is_active', 'status'])

        game.save(update_fields=update_fields)
        return game

