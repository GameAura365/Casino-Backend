"""
Matches Domain Validators.
"""
from decimal import Decimal
from rest_framework import serializers


def validate_match_entry(amount, min_coins, max_coins):
    d_amount = Decimal(str(amount))
    if d_amount < min_coins or d_amount > max_coins:
        raise serializers.ValidationError(f"Entry stake must be within [{min_coins}, {max_coins}].")
    return d_amount

