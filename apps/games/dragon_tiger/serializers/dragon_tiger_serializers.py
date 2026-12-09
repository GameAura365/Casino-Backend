"""
Dragon Tiger Serializers.
Handles input validation and response shaping.
"""
from decimal import Decimal
from rest_framework import serializers
from apps.games.dragon_tiger.constants import DragonTigerSelection


class EnterRoomRequestSerializer(serializers.Serializer):
    room_id = serializers.IntegerField(required=False, allow_null=True, default=None)


class PlaceBetRequestSerializer(serializers.Serializer):
    room_id = serializers.IntegerField(required=True)
    round_id = serializers.IntegerField(required=True)
    selection = serializers.ChoiceField(choices=[c[0] for c in DragonTigerSelection.choices])
    bet_amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('1.00'))


class ConfirmBetRequestSerializer(serializers.Serializer):
    room_id = serializers.IntegerField(required=True)
    round_id = serializers.IntegerField(required=True)
    selection = serializers.ChoiceField(choices=[c[0] for c in DragonTigerSelection.choices])
    bet_amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('1.00'))
    client_request_id = serializers.CharField(max_length=64, required=False, allow_blank=True, default='')


class UpdateBetRequestSerializer(serializers.Serializer):
    room_id = serializers.IntegerField(required=True)
    round_id = serializers.IntegerField(required=True)
    selection = serializers.ChoiceField(choices=[c[0] for c in DragonTigerSelection.choices])
    bet_amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('1.00'))


class DealRequestSerializer(serializers.Serializer):
    room_id = serializers.IntegerField(required=True)
    round_id = serializers.IntegerField(required=True)


class BetHistorySerializer(serializers.Serializer):
    bet_id = serializers.IntegerField(source='id')
    round_id = serializers.IntegerField(source='round.id')
    round_number = serializers.CharField(source='round.round_number')
    selection = serializers.CharField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, coerce_to_string=False)
    payout = serializers.DecimalField(max_digits=12, decimal_places=2, coerce_to_string=False)
    win_status = serializers.CharField()
    round_result = serializers.CharField(source='round.result')
    dragon_card = serializers.JSONField(source='round.dragon_card')
    tiger_card = serializers.JSONField(source='round.tiger_card')
    created_at = serializers.DateTimeField()

