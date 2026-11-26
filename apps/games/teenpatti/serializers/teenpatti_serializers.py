"""
Serializers for Enterprise Teen Patti APIs.
"""
from rest_framework import serializers


class JoinRoomSerializer(serializers.Serializer):
    room_id = serializers.IntegerField(required=False, allow_null=True)


class PlaceBetSerializer(serializers.Serializer):
    room_id = serializers.IntegerField()
    round_id = serializers.IntegerField(required=False, allow_null=True)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    idempotency_key = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)


class DealSerializer(serializers.Serializer):
    room_id = serializers.IntegerField()
    allow_bots = serializers.BooleanField(required=False, default=False)


class RoundActionSerializer(serializers.Serializer):
    round_id = serializers.IntegerField()
    idempotency_key = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)


class RaiseSerializer(serializers.Serializer):
    round_id = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    idempotency_key = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)


class SideShowSerializer(serializers.Serializer):
    round_id = serializers.IntegerField()
    action = serializers.ChoiceField(choices=['REQUEST', 'ACCEPT', 'REJECT'], default='REQUEST')
    target_user_id = serializers.IntegerField(required=False, allow_null=True)
    request_id = serializers.IntegerField(required=False, allow_null=True)

