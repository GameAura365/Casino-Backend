from rest_framework import serializers
from .models import Transaction


class TransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Transaction
        fields = (
            'id',
            'tx_id',
            'tx_type',
            'amount',
            'status',
            'description',
            'created_at',
        )
        read_only_fields = fields

