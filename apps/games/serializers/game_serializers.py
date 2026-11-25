"""
Game Serializers.
"""
from decimal import Decimal
from rest_framework import serializers
from apps.games.models import Game


class GameDetailSerializer(serializers.ModelSerializer):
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
    class Meta:
        model = Game
        fields = '__all__'


class GameUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Game
        fields = '__all__'


class GameEntryLimitsConfigSerializer(serializers.Serializer):
    min_entry_coins = serializers.DecimalField(max_digits=12, decimal_places=2, required=True, min_value=Decimal('0.01'))
    max_entry_coins = serializers.DecimalField(max_digits=12, decimal_places=2, required=True, min_value=Decimal('0.01'))
    platform_fee_percent = serializers.DecimalField(max_digits=5, decimal_places=2, required=False, min_value=Decimal('0.00'), max_value=Decimal('100.00'))
    preset_entry_stakes = serializers.ListField(child=serializers.DecimalField(max_digits=12, decimal_places=2), required=False)


class GameRulesAndPlayersConfigSerializer(serializers.Serializer):
    min_players = serializers.IntegerField(required=True, min_value=2)
    max_players = serializers.IntegerField(required=True, min_value=2)
    supported_player_counts = serializers.ListField(child=serializers.IntegerField(min_value=2), required=False)
    rules_text = serializers.CharField(required=False, allow_blank=True)
    rules_config = serializers.DictField(required=False)


class GameStatusToggleSerializer(serializers.Serializer):
    status = serializers.CharField(required=False)
    is_active = serializers.BooleanField(required=False)

