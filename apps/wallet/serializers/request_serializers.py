"""
Coin Purchase & Selling Request Serializers.
"""
from rest_framework import serializers
from apps.wallet.models import CoinPurchaseRequest, CoinSellingRequest


class CoinPurchaseRequestSerializer(serializers.ModelSerializer):
    player_username = serializers.CharField(source='user.username', read_only=True)
    player_phone = serializers.CharField(source='user.phone', read_only=True)
    agent_username = serializers.CharField(source='agent.username', read_only=True)

    class Meta:
        model = CoinPurchaseRequest
        fields = (
            'id',
            'request_id',
            'player_username',
            'player_phone',
            'agent_username',
            'amount',
            'status',
            'payment_mode',
            'payment_reference',
            'payment_proof',
            'user_notes',
            'agent_remarks',
            'verified_at',
            'created_at',
        )


class CoinSellingRequestSerializer(serializers.ModelSerializer):
    player_username = serializers.CharField(source='user.username', read_only=True)
    player_phone = serializers.CharField(source='user.phone', read_only=True)
    agent_username = serializers.CharField(source='agent.username', read_only=True)

    class Meta:
        model = CoinSellingRequest
        fields = (
            'id',
            'request_id',
            'player_username',
            'player_phone',
            'agent_username',
            'amount',
            'status',
            'payout_mode',
            'account_holder_name',
            'account_number',
            'ifsc_code',
            'bank_name',
            'upi_id',
            'user_notes',
            'payment_reference',
            'payment_proof',
            'agent_remarks',
            'approved_at',
            'created_at',
        )

