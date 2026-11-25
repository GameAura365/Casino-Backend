"""
Wallet Domain Serializers.
"""
from rest_framework import serializers
from apps.wallet.models import Wallet, WalletTransaction


class WalletSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)
    total_balance = serializers.DecimalField(max_digits=15, decimal_places=2, read_only=True)

    class Meta:
        model = Wallet
        fields = (
            'id',
            'username',
            'available_coins',
            'locked_coins',
            'total_balance',
            'is_locked',
            'updated_at',
        )


class WalletTransactionSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)

    class Meta:
        model = WalletTransaction
        fields = (
            'tx_id',
            'username',
            'transaction_type',
            'category',
            'amount',
            'available_balance_before',
            'available_balance_after',
            'locked_balance_before',
            'locked_balance_after',
            'reference_id',
            'description',
            'created_at',
        )

