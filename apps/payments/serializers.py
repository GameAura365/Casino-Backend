from rest_framework import serializers
from .models import TopUpOrder, WithdrawalRequest


class TopUpOrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = TopUpOrder
        fields = (
            'id',
            'order_id',
            'fiat_amount',
            'coins_awarded',
            'payment_gateway',
            'gateway_reference',
            'status',
            'created_at',
        )
        read_only_fields = ('id', 'order_id', 'status', 'created_at')


class WithdrawalRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = WithdrawalRequest
        fields = (
            'id',
            'coins_amount',
            'fiat_amount',
            'bank_account_info',
            'status',
            'admin_remark',
            'created_at',
        )
        read_only_fields = ('id', 'status', 'admin_remark', 'created_at')

