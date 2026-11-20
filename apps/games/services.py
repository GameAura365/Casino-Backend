"""
Service layer for Game Management and Admin Configurations.
Encapsulates business rules, coin entry limit validations, player configurations,
and operational status controls.
"""
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from .models import Game


class GameManagementService:
    """
    Centralized service for managing Game entities and their configurations.
    """

    @classmethod
    def get_all_games(
        cls,
        status_filter: str = None,
        game_type: str = None,
        search_query: str = None,
        is_active: bool = None
    ):
        """
        Retrieves games queryset with filtering for admin consoles or catalogs.
        """
        qs = Game.objects.all()

        if status_filter:
            qs = qs.filter(status__iexact=status_filter.strip())

        if is_active is not None:
            qs = qs.filter(is_active=is_active)

        if game_type:
            qs = qs.filter(game_type__iexact=game_type.strip())

        if search_query:
            q = search_query.strip()
            qs = qs.filter(
                Q(title__icontains=q) |
                Q(slug__icontains=q) |
                Q(description__icontains=q) |
                Q(rules_text__icontains=q)
            )

        return qs.order_by('title')

    @classmethod
    def get_active_games(cls, game_type: str = None, search_query: str = None):
        """
        Retrieves only active and playable games for player game lobbies.
        """
        qs = Game.objects.filter(is_active=True, status=Game.Status.ACTIVE)

        if game_type:
            qs = qs.filter(game_type__iexact=game_type.strip())

        if search_query:
            q = search_query.strip()
            qs = qs.filter(
                Q(title__icontains=q) |
                Q(slug__icontains=q) |
                Q(description__icontains=q)
            )

        return qs.order_by('title')

    @classmethod
    def get_game_by_id_or_slug(cls, identifier: int | str) -> Game:
        """
        1. Select Game functionality:
        Retrieves a game entity by integer ID or unique slug.
        """
        if isinstance(identifier, int) or (isinstance(identifier, str) and identifier.isdigit()):
            try:
                return Game.objects.get(id=int(identifier))
            except Game.DoesNotExist:
                raise ValidationError({"game": f"Game with ID '{identifier}' does not exist."})
        else:
            try:
                return Game.objects.get(slug=str(identifier).strip())
            except Game.DoesNotExist:
                raise ValidationError({"game": f"Game with slug '{identifier}' does not exist."})

    @classmethod
    @transaction.atomic
    def create_game(cls, data: dict) -> Game:
        """
        Creates a new Game configuration with full domain validation.
        """
        game = Game(**data)
        game.full_clean()
        game.save()
        return game

    @classmethod
    @transaction.atomic
    def update_game(cls, game: Game, data: dict) -> Game:
        """
        Updates general attributes and configurations of a Game.
        """
        for field, value in data.items():
            if hasattr(game, field):
                setattr(game, field, value)

        game.full_clean()
        game.save()
        return game

    @classmethod
    @transaction.atomic
    def configure_entry_limits(
        cls,
        game: Game,
        min_entry_coins: Decimal,
        max_entry_coins: Decimal,
        platform_fee_percent: Decimal = None,
        preset_entry_stakes: list = None
    ) -> Game:
        """
        6. Configure Game Entry Coin Limits:
        Validates and configures coin entry stakes and platform rake percentage.
        """
        min_coins = Decimal(str(min_entry_coins))
        max_coins = Decimal(str(max_entry_coins))

        if min_coins <= Decimal('0.00'):
            raise ValidationError({"min_entry_coins": "Minimum entry coins must be greater than zero."})

        if max_coins < min_coins:
            raise ValidationError({
                "max_entry_coins": f"Maximum entry coins ({max_coins}) cannot be less than minimum entry coins ({min_coins})."
            })

        game.min_entry_coins = min_coins
        game.max_entry_coins = max_coins

        if platform_fee_percent is not None:
            fee = Decimal(str(platform_fee_percent))
            if not (Decimal('0.00') <= fee <= Decimal('100.00')):
                raise ValidationError({"platform_fee_percent": "Platform fee percentage must be between 0.00% and 100.00%."})
            game.platform_fee_percent = fee

        if preset_entry_stakes is not None:
            if not isinstance(preset_entry_stakes, list):
                raise ValidationError({"preset_entry_stakes": "Preset entry stakes must be a list of numeric values."})
            validated_presets = []
            for stake in preset_entry_stakes:
                d_stake = Decimal(str(stake))
                if d_stake < min_coins or d_stake > max_coins:
                    raise ValidationError({
                        "preset_entry_stakes": f"Stake preset '{stake}' is outside the allowed range [{min_coins}, {max_coins}]."
                    })
                validated_presets.append(float(d_stake))
            game.preset_entry_stakes = sorted(list(set(validated_presets)))

        game.full_clean()
        game.save(update_fields=['min_entry_coins', 'max_entry_coins', 'platform_fee_percent', 'preset_entry_stakes', 'updated_at'])
        return game

    @classmethod
    @transaction.atomic
    def configure_rules_and_players(
        cls,
        game: Game,
        min_players: int,
        max_players: int,
        supported_player_counts: list = None,
        rules_text: str = None,
        rules_config: dict = None
    ) -> Game:
        """
        7. Configure Game Rules and Supported Player Counts:
        Validates minimum and maximum players, discrete room capacity configurations,
        rules description, and structured engine parameters.
        """
        min_p = int(min_players)
        max_p = int(max_players)

        if min_p < 2:
            raise ValidationError({"min_players": "Minimum players must be at least 2."})

        if max_p < min_p:
            raise ValidationError({
                "max_players": f"Maximum players ({max_p}) cannot be less than minimum players ({min_p})."
            })

        game.min_players = min_p
        game.max_players = max_p

        if supported_player_counts is not None:
            if not isinstance(supported_player_counts, list):
                raise ValidationError({"supported_player_counts": "Supported player counts must be a list of integers."})
            validated_counts = []
            for count in supported_player_counts:
                ic = int(count)
                if ic < min_p or ic > max_p:
                    raise ValidationError({
                        "supported_player_counts": f"Player count '{count}' must be between {min_p} and {max_p}."
                    })
                validated_counts.append(ic)
            game.supported_player_counts = sorted(list(set(validated_counts)))
        else:
            game.supported_player_counts = [min_p, max_p] if min_p != max_p else [min_p]

        if rules_text is not None:
            game.rules_text = str(rules_text).strip()

        if rules_config is not None:
            if not isinstance(rules_config, dict):
                raise ValidationError({"rules_config": "Rules configuration must be a valid JSON dictionary."})
            game.rules_config = rules_config

        game.full_clean()
        game.save(update_fields=['min_players', 'max_players', 'supported_player_counts', 'rules_text', 'rules_config', 'updated_at'])
        return game

    @classmethod
    @transaction.atomic
    def toggle_game_status(cls, game: Game, new_status: str = None, is_active: bool = None) -> Game:
        """
        Activates, deactivates, or places game into maintenance mode.
        """
        update_fields = ['updated_at']

        if new_status:
            status_upper = str(new_status).upper().strip()
            if status_upper not in Game.Status.values:
                raise ValidationError({
                    "status": f"Invalid status '{new_status}'. Allowed choices are: {Game.Status.values}."
                })
            game.status = status_upper
            update_fields.append('status')

        if is_active is not None:
            game.is_active = bool(is_active)
            update_fields.append('is_active')
        elif not new_status:
            # Simple toggle if nothing specified
            game.is_active = not game.is_active
            game.status = Game.Status.ACTIVE if game.is_active else Game.Status.INACTIVE
            update_fields.extend(['is_active', 'status'])

        game.save(update_fields=update_fields)
        return game

