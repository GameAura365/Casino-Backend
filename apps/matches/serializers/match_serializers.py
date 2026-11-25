"""
Matches Serializers.
"""
from rest_framework import serializers
from apps.matches.models import GameRoom, RoomPlayer, GameSession, GameResult


class GameRoomSerializer(serializers.ModelSerializer):
    game_title = serializers.CharField(source='game.title', read_only=True)
    current_players = serializers.IntegerField(source='current_players_count', read_only=True)

    class Meta:
        model = GameRoom
        fields = (
            'id',
            'name',
            'room_code',
            'game',
            'game_title',
            'min_entry_coins',
            'max_entry_coins',
            'entry_fee_coins',
            'min_players',
            'max_players',
            'current_players',
            'status',
            'match_status',
            'is_active',
            'created_at',
        )


class RoomPlayerSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source='display_name', read_only=True)

    class Meta:
        model = RoomPlayer
        fields = (
            'id',
            'seat_number',
            'name',
            'is_bot',
            'status',
            'coins_locked',
            'joined_at',
        )


class GameSessionSerializer(serializers.ModelSerializer):
    class Meta:
        model = GameSession
        fields = (
            'session_code',
            'status',
            'total_pot',
            'platform_fee_percent',
            'started_at',
            'ended_at',
            'is_settled',
        )


class GameResultSerializer(serializers.ModelSerializer):
    winner_username = serializers.CharField(source='winner.username', read_only=True)

    class Meta:
        model = GameResult
        fields = (
            'winner_username',
            'winning_amount',
            'platform_fee_collected',
            'net_payout',
            'settlement_status',
            'completed_at',
        )

