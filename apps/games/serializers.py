"""
Serializers for Game Management and Admin Configurations.
"""
from decimal import Decimal
from rest_framework import serializers
from .models import Game


class GameDetailSerializer(serializers.ModelSerializer):
    """
    1. Select Game / Game Details Serializer:
    Comprehensive representation of game configuration including entry limits,
    rules, player capacities, and operational status.
    """
    is_playable = serializers.BooleanField(read_only=True)
    game_type_display = serializers.CharField(source='get_game_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = Game
        fields = (
            'id',
            'title',
            'slug',
            'game_type',
            'game_type_display',
            'description',
            'icon',
            'banner',
            'status',
            'status_display',
            'is_active',
            'is_playable',
            'min_entry_coins',
            'max_entry_coins',
            'platform_fee_percent',
            'preset_entry_stakes',
            'min_players',
            'max_players',
            'supported_player_counts',
            'rules_text',
            'rules_config',
            'created_at',
            'updated_at',
        )
        read_only_fields = ('id', 'slug', 'created_at', 'updated_at', 'is_playable')


class GameListSerializer(serializers.ModelSerializer):
    """
    5. View All Games Serializer:
    Compact representation of games for catalog and admin overviews.
    """
    is_playable = serializers.BooleanField(read_only=True)
    game_type_display = serializers.CharField(source='get_game_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = Game
        fields = (
            'id',
            'title',
            'slug',
            'game_type',
            'game_type_display',
            'status',
            'status_display',
            'is_active',
            'is_playable',
            'min_entry_coins',
            'max_entry_coins',
            'platform_fee_percent',
            'min_players',
            'max_players',
            'supported_player_counts',
            'icon',
            'updated_at',
        )
        read_only_fields = fields


class GameCreateSerializer(serializers.ModelSerializer):
    """
    Admin Create Game Serializer:
    Validates complete configuration payload when adding a new multiplayer game.
    """
    slug = serializers.SlugField(required=False, allow_blank=True)
    min_entry_coins = serializers.DecimalField(max_digits=12, decimal_places=2, default=Decimal('10.00'), min_value=Decimal('0.01'))
    max_entry_coins = serializers.DecimalField(max_digits=12, decimal_places=2, default=Decimal('5000.00'), min_value=Decimal('0.01'))
    platform_fee_percent = serializers.DecimalField(max_digits=5, decimal_places=2, default=Decimal('5.00'), min_value=Decimal('0.00'), max_value=Decimal('100.00'))
    min_players = serializers.IntegerField(default=2, min_value=2)
    max_players = serializers.IntegerField(default=4, min_value=2)

    class Meta:
        model = Game
        fields = (
            'title',
            'slug',
            'game_type',
            'description',
            'icon',
            'banner',
            'status',
            'is_active',
            'min_entry_coins',
            'max_entry_coins',
            'platform_fee_percent',
            'preset_entry_stakes',
            'min_players',
            'max_players',
            'supported_player_counts',
            'rules_text',
            'rules_config',
        )

    def validate(self, attrs):
        min_coins = attrs.get('min_entry_coins', Decimal('10.00'))
        max_coins = attrs.get('max_entry_coins', Decimal('5000.00'))
        if max_coins < min_coins:
            raise serializers.ValidationError({
                'max_entry_coins': f'Maximum entry coins ({max_coins}) cannot be less than minimum entry coins ({min_coins}).'
            })

        min_p = attrs.get('min_players', 2)
        max_p = attrs.get('max_players', 4)
        if max_p < min_p:
            raise serializers.ValidationError({
                'max_players': f'Maximum players ({max_p}) cannot be less than minimum players ({min_p}).'
            })

        player_counts = attrs.get('supported_player_counts')
        if player_counts:
            for count in player_counts:
                if not isinstance(count, int) or count < min_p or count > max_p:
                    raise serializers.ValidationError({
                        'supported_player_counts': f'Each supported player count ({count}) must be between {min_p} and {max_p}.'
                    })

        preset_stakes = attrs.get('preset_entry_stakes')
        if preset_stakes:
            for stake in preset_stakes:
                try:
                    d_stake = Decimal(str(stake))
                    if d_stake < min_coins or d_stake > max_coins:
                        raise serializers.ValidationError({
                            'preset_entry_stakes': f"Preset stake '{stake}' must be within [{min_coins}, {max_coins}]."
                        })
                except (ValueError, TypeError):
                    raise serializers.ValidationError({'preset_entry_stakes': f"Invalid stake value '{stake}'."})

        return attrs


class GameUpdateSerializer(serializers.ModelSerializer):
    """
    Admin Update Game Serializer:
    Allows partial or full updates of game metadata and configuration.
    """
    min_entry_coins = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, min_value=Decimal('0.01'))
    max_entry_coins = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, min_value=Decimal('0.01'))
    platform_fee_percent = serializers.DecimalField(max_digits=5, decimal_places=2, required=False, min_value=Decimal('0.00'), max_value=Decimal('100.00'))
    min_players = serializers.IntegerField(required=False, min_value=2)
    max_players = serializers.IntegerField(required=False, min_value=2)

    class Meta:
        model = Game
        fields = (
            'title',
            'game_type',
            'description',
            'icon',
            'banner',
            'status',
            'is_active',
            'min_entry_coins',
            'max_entry_coins',
            'platform_fee_percent',
            'preset_entry_stakes',
            'min_players',
            'max_players',
            'supported_player_counts',
            'rules_text',
            'rules_config',
        )

    def validate(self, attrs):
        instance = getattr(self, 'instance', None)
        min_coins = attrs.get('min_entry_coins', instance.min_entry_coins if instance else Decimal('10.00'))
        max_coins = attrs.get('max_entry_coins', instance.max_entry_coins if instance else Decimal('5000.00'))
        if max_coins < min_coins:
            raise serializers.ValidationError({
                'max_entry_coins': f'Maximum entry coins ({max_coins}) cannot be less than minimum entry coins ({min_coins}).'
            })

        min_p = attrs.get('min_players', instance.min_players if instance else 2)
        max_p = attrs.get('max_players', instance.max_players if instance else 4)
        if max_p < min_p:
            raise serializers.ValidationError({
                'max_players': f'Maximum players ({max_p}) cannot be less than minimum players ({min_p}).'
            })

        return attrs


class GameEntryLimitsConfigSerializer(serializers.Serializer):
    """
    6. Configure Game Entry Coin Limits Serializer:
    Admin endpoint dedicated to adjusting coin stakes and rake.
    """
    min_entry_coins = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=True,
        min_value=Decimal('0.01'),
        help_text="Minimum allowed entry coin stake (must be > 0.00)"
    )
    max_entry_coins = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=True,
        min_value=Decimal('0.01'),
        help_text="Maximum allowed entry coin stake (must be >= min_entry_coins)"
    )
    platform_fee_percent = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        required=False,
        min_value=Decimal('0.00'),
        max_value=Decimal('100.00'),
        help_text="Platform commission rake percentage e.g. 5.00 for 5%"
    )
    preset_entry_stakes = serializers.ListField(
        child=serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01')),
        required=False,
        allow_empty=True,
        help_text="List of quick-select entry coin values e.g. [10, 25, 50, 100, 250, 500]"
    )

    def validate(self, attrs):
        min_coins = attrs['min_entry_coins']
        max_coins = attrs['max_entry_coins']
        if max_coins < min_coins:
            raise serializers.ValidationError({
                'max_entry_coins': f'Maximum entry coins ({max_coins}) cannot be less than minimum entry coins ({min_coins}).'
            })

        presets = attrs.get('preset_entry_stakes')
        if presets:
            for stake in presets:
                if stake < min_coins or stake > max_coins:
                    raise serializers.ValidationError({
                        'preset_entry_stakes': f"Preset stake '{stake}' must be within [{min_coins}, {max_coins}]."
                    })
        return attrs


class GameRulesAndPlayersConfigSerializer(serializers.Serializer):
    """
    7. Configure Game Rules and Supported Player Counts Serializer:
    Admin endpoint dedicated to setting minimum/maximum players, allowed room counts,
    and gameplay rules text or structured configurations.
    """
    min_players = serializers.IntegerField(
        required=True,
        min_value=2,
        help_text="Minimum players needed to start a match (must be >= 2)"
    )
    max_players = serializers.IntegerField(
        required=True,
        min_value=2,
        help_text="Maximum room capacity for this game"
    )
    supported_player_counts = serializers.ListField(
        child=serializers.IntegerField(min_value=2),
        required=False,
        allow_empty=True,
        help_text="Discrete allowed player counts e.g. [2, 4]"
    )
    rules_text = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Detailed rules explanation and match guides"
    )
    rules_config = serializers.DictField(
        required=False,
        help_text="Structured game engine parameters (JSON dictionary)"
    )

    def validate(self, attrs):
        min_p = attrs['min_players']
        max_p = attrs['max_players']
        if max_p < min_p:
            raise serializers.ValidationError({
                'max_players': f'Maximum players ({max_p}) cannot be less than minimum players ({min_p}).'
            })

        player_counts = attrs.get('supported_player_counts')
        if player_counts:
            for count in player_counts:
                if count < min_p or count > max_p:
                    raise serializers.ValidationError({
                        'supported_player_counts': f"Player count '{count}' must be between {min_p} and {max_p}."
                    })
        return attrs


class GameStatusToggleSerializer(serializers.Serializer):
    """
    Admin toggle or set game operational status (ACTIVE, MAINTENANCE, INACTIVE).
    """
    status = serializers.ChoiceField(
        choices=Game.Status.choices,
        required=False,
        help_text="Operational status: ACTIVE, MAINTENANCE, or INACTIVE"
    )
    is_active = serializers.BooleanField(
        required=False,
        help_text="Master toggle for game visibility and room creation"
    )
