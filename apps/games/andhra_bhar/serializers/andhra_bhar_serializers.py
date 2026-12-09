"""
Andhra Bhar Serializers.
"""
from decimal import Decimal
from rest_framework import serializers
from ..constants import AndhraBharSelection, DEFAULT_COUNTDOWN_SECONDS


class CreateGameRequestSerializer(serializers.Serializer):
    """
    Request serializer for POST /api/game/create
    Supports both camelCase and snake_case:
    - userId / user_id (optional, uses request.user if omitted)
    - selection / selectedSide
    - betAmount / bet_amount
    - countdown (optional, 1-60s)
    """
    userId = serializers.CharField(required=False, allow_null=True, default=None)
    user_id = serializers.CharField(required=False, allow_null=True, default=None)
    selection = serializers.CharField(required=True)
    betAmount = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, default=None)
    bet_amount = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, default=None)
    countdown = serializers.IntegerField(required=False, default=DEFAULT_COUNTDOWN_SECONDS, min_value=1, max_value=60)

    def validate_selection(self, value):
        clean = (value or '').strip().upper()
        allowed = [c[0] for c in AndhraBharSelection.choices]
        if clean not in allowed:
            raise serializers.ValidationError(f"Invalid selection '{value}'. Must be one of {allowed}.")
        return clean

    def validate(self, attrs):
        # Resolve betAmount from either betAmount or bet_amount
        amt = attrs.get('betAmount')
        if amt is None:
            amt = attrs.get('bet_amount')
        if amt is None:
            raise serializers.ValidationError({"betAmount": "Please set a bet amount before starting the game."})
        if amt <= Decimal('0.00'):
            raise serializers.ValidationError({"betAmount": "Please set a bet amount before starting the game."})
        attrs['resolved_bet_amount'] = amt
        return attrs


class UpdateGameBetSerializer(serializers.Serializer):
    selection = serializers.CharField(required=True)
    betAmount = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, default=None)
    bet_amount = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, default=None)

    def validate_selection(self, value):
        clean = (value or '').strip().upper()
        allowed = [c[0] for c in AndhraBharSelection.choices]
        if clean not in allowed:
            raise serializers.ValidationError(f"Invalid selection '{value}'. Must be one of {allowed}.")
        return clean

    def validate(self, attrs):
        amt = attrs.get('betAmount')
        if amt is None:
            amt = attrs.get('bet_amount')
        if amt is None or amt <= Decimal('0.00'):
            raise serializers.ValidationError({"betAmount": "Please set a valid bet amount."})
        attrs['resolved_bet_amount'] = amt
        return attrs


class GameStatusResponseSerializer(serializers.Serializer):
    """Response serializer for GET /api/game/{gameId}"""
    gameId = serializers.CharField()
    remainingTime = serializers.IntegerField()
    status = serializers.CharField()


class GameResultResponseSerializer(serializers.Serializer):
    """Response serializer for GET /api/game/{gameId}/result"""
    gameId = serializers.CharField()
    selection = serializers.CharField()
    result = serializers.CharField()
    status = serializers.CharField()
    betAmount = serializers.DecimalField(max_digits=12, decimal_places=2, coerce_to_string=False)
    winAmount = serializers.DecimalField(max_digits=12, decimal_places=2, coerce_to_string=False)


class GameHistorySerializer(serializers.Serializer):
    """Serializer for user game round history."""
    game_id = serializers.CharField()
    selected_side = serializers.CharField()
    bet_amount = serializers.DecimalField(max_digits=12, decimal_places=2, coerce_to_string=False)
    result = serializers.CharField()
    game_status = serializers.CharField()
    payout_amount = serializers.DecimalField(max_digits=12, decimal_places=2, coerce_to_string=False)
    start_time = serializers.DateTimeField()
    end_time = serializers.DateTimeField()
    created_at = serializers.DateTimeField()

