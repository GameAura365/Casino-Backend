"""
DRF Serializers for Rummy Rooms, Gameplay Actions, and Wallet Endpoints.
"""
from decimal import Decimal
from rest_framework import serializers
from apps.games.rummy.models import RummyRoom
from apps.wallets.models import WalletTransaction


class RummyRoomSerializer(serializers.ModelSerializer):
    class Meta:
        model = RummyRoom
        fields = [
            'id',
            'room_name',
            'min_bet',
            'max_bet',
            'min_players',
            'max_players',
            'commission_rate',
            'turn_seconds',
            'status',
            'created_at',
        ]


class JoinRoomSerializer(serializers.Serializer):
    room_id = serializers.UUIDField(required=True)
    bet_amount = serializers.DecimalField(max_digits=15, decimal_places=2, min_value=Decimal('0.01'))


class StartGameSerializer(serializers.Serializer):
    game_id = serializers.UUIDField(required=False)
    room_id = serializers.UUIDField(required=False)


class DrawCardSerializer(serializers.Serializer):
    game_id = serializers.UUIDField(required=True)
    source = serializers.ChoiceField(choices=['closed', 'open'], default='closed')


class DiscardCardSerializer(serializers.Serializer):
    game_id = serializers.UUIDField(required=True)
    card = serializers.CharField(max_length=24, required=True)


class DeclareGameSerializer(serializers.Serializer):
    game_id = serializers.UUIDField(required=True)
    discard_card = serializers.CharField(max_length=24, required=False, allow_blank=True, allow_null=True)
    groups = serializers.ListField(
        child=serializers.ListField(child=serializers.CharField(max_length=24)),
        required=False,
        allow_null=True,
    )


class DropGameSerializer(serializers.Serializer):
    game_id = serializers.UUIDField(required=True)


class StartNextGameSerializer(serializers.Serializer):
    room_id = serializers.UUIDField(required=True)


class RummyWalletTransactionSerializer(serializers.ModelSerializer):
    type = serializers.CharField(source='transaction_type')

    class Meta:
        model = WalletTransaction
        fields = [
            'id',
            'user_id',
            'type',
            'category',
            'amount',
            'available_balance_before',
            'available_balance_after',
            'reference_id',
            'description',
            'created_at',
        ]

