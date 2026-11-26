"""
Lucky 7 Serializers.
"""
from decimal import Decimal
from rest_framework import serializers


class PlaceBetSerializer(serializers.Serializer):
    betType = serializers.CharField(required=False)
    bet_type = serializers.CharField(required=False)
    betAmount = serializers.DecimalField(max_digits=12, decimal_places=2, required=False)
    bet_amount = serializers.DecimalField(max_digits=12, decimal_places=2, required=False)

    def validate(self, attrs):
        bet_type = attrs.get('betType') or attrs.get('bet_type')
        bet_amount = attrs.get('betAmount') if attrs.get('betAmount') is not None else attrs.get('bet_amount')

        if not bet_type:
            raise serializers.ValidationError({"betType": "Please select BELOW_7, EXACT_7, or ABOVE_7."})
        if bet_amount is None or Decimal(bet_amount) <= Decimal('0.00'):
            raise serializers.ValidationError({"betAmount": "Bet amount must be greater than 0."})

        return {
            'bet_type': str(bet_type).strip().upper(),
            'bet_amount': Decimal(bet_amount),
        }

