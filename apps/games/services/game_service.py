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
        cls._sync_rooms_for_game(game, sync_limits=True, sync_status=('status' in data or 'is_active' in data))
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
            if is_active is None:
                game.is_active = (status_upper == Game.Status.ACTIVE)
                update_fields.append('is_active')
            update_fields.append('status')

        if is_active is not None:
            game.is_active = bool(is_active)
            if not new_status:
                game.status = Game.Status.ACTIVE if game.is_active else Game.Status.INACTIVE
                update_fields.append('status')
            update_fields.append('is_active')
        elif not new_status:
            game.is_active = not game.is_active
            game.status = Game.Status.ACTIVE if game.is_active else Game.Status.INACTIVE
            update_fields.extend(['is_active', 'status'])

        game.save(update_fields=list(dict.fromkeys(update_fields)))
        cls._sync_rooms_for_game(game, sync_limits=False, sync_status=True)
        return game

    @classmethod
    def _sync_rooms_for_game(cls, game: Game, sync_limits: bool = False, sync_status: bool = False) -> None:
        """Propagate Manager game limits and active/disabled status to associated rooms."""
        from apps.rooms.models import GameRoom
        slug = (game.slug or '').lower()
        is_playable = bool(game.is_active and game.status == Game.Status.ACTIVE)

        if sync_limits:
            for room in GameRoom.objects.filter(game=game):
                new_min = max(room.min_entry_coins, game.min_entry_coins)
                new_max = min(room.max_entry_coins, game.max_entry_coins)
                if new_max < new_min:
                    new_min, new_max = game.min_entry_coins, game.max_entry_coins
                if room.min_entry_coins != new_min or room.max_entry_coins != new_max:
                    room.min_entry_coins = new_min
                    room.max_entry_coins = new_max
                    room.save(update_fields=['min_entry_coins', 'max_entry_coins', 'updated_at'])

        if 'dragon' in slug:
            from apps.games.dragon_tiger.models import DragonTigerRoom
            updates = {}
            if sync_limits:
                updates['min_bet'] = game.min_entry_coins
                updates['max_bet'] = game.max_entry_coins
            if sync_status:
                updates['status'] = 'active' if is_playable else 'inactive'
            if updates:
                DragonTigerRoom.objects.all().update(**updates)
        elif 'teen' in slug:
            from apps.games.teenpatti.models import TeenPattiRoom
            updates = {}
            if sync_limits:
                updates['min_bet'] = game.min_entry_coins
                updates['max_bet'] = game.max_entry_coins
            if sync_status:
                updates['status'] = 'ACTIVE' if is_playable else 'INACTIVE'
            if updates:
                TeenPattiRoom.objects.all().update(**updates)
        elif 'rummy' in slug:
            from apps.games.rummy.models import RummyRoom
            updates = {}
            if sync_limits:
                updates['min_bet'] = game.min_entry_coins
                updates['max_bet'] = game.max_entry_coins
            if sync_status:
                updates['status'] = 'ACTIVE' if is_playable else 'INACTIVE'
            if updates:
                RummyRoom.objects.all().update(**updates)

        try:
            from asgiref.sync import async_to_sync
            from channels.layers import get_channel_layer
            channel_layer = get_channel_layer()
            if channel_layer is not None:
                async_to_sync(channel_layer.group_send)(
                    "casino_manager_live",
                    {
                        "type": "dragon_tiger_broadcast",
                        "payload": {
                            "type": "game_config_updated",
                            "game_id": game.id,
                            "slug": game.slug,
                            "title": game.title,
                            "min_entry_coins": float(game.min_entry_coins),
                            "max_entry_coins": float(game.max_entry_coins),
                            "status": game.status,
                            "is_active": game.is_active,
                        },
                    },
                )
        except Exception:
            pass

