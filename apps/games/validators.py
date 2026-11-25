"""
Game Domain Validators.
"""
from decimal import Decimal
from rest_framework import serializers


def validate_entry_coins(min_entry, max_entry):
    if min_entry <= Decimal('0.00'):
        raise serializers.ValidationError("Minimum entry coins must be greater than zero.")
    if max_entry < min_entry:
        raise serializers.ValidationError("Maximum entry coins cannot be less than minimum entry coins.")


def validate_players(min_p, max_p):
    if min_p < 2:
        raise serializers.ValidationError("Minimum players must be at least 2.")
    if max_p < min_p:
        raise serializers.ValidationError("Maximum players cannot be less than minimum players.")

