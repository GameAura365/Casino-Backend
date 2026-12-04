"""
Constants and Configuration for Lucky 7 Dice Game.
"""
from decimal import Decimal
from django.db import models


class Lucky7BetType(models.TextChoices):
    BELOW_7 = 'BELOW_7', 'Below 7 (Total < 7)'
    EXACT_7 = 'EXACT_7', 'Exact 7 (Total = 7)'
    ABOVE_7 = 'ABOVE_7', 'Above 7 (Total > 7)'


class Lucky7WinStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending'
    WIN = 'WIN', 'Win'
    LOSS = 'LOSS', 'Loss'


PAYOUT_MULTIPLIERS = {
    Lucky7BetType.BELOW_7: Decimal('2.00'),
    Lucky7BetType.ABOVE_7: Decimal('2.00'),
    Lucky7BetType.EXACT_7: Decimal('5.00'),
}

DEFAULT_COUNTDOWN_SECONDS = 20
MIN_BET_AMOUNT = Decimal('1.00')
MAX_BET_AMOUNT = Decimal('100000.00')

