"""
Wallet Domain Validators.
"""
from decimal import Decimal
from rest_framework import serializers
from core.validators import validate_coin_amount


def validate_purchase_amount(value):
    val = validate_coin_amount(value)
    if val < Decimal('1.00'):
        raise serializers.ValidationError("Minimum coin purchase is 1 coin.")
    return val


def validate_selling_amount(value):
    val = validate_coin_amount(value)
    if val < Decimal('1.00'):
        raise serializers.ValidationError("Minimum coin redemption is 1 coin.")
    return val

