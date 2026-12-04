"""
Andhra Bhar Game Constants and Enumerations.
"""
from django.db import models
from decimal import Decimal


class AndhraBharSelection(models.TextChoices):
    ANDHRA = 'ANDHRA', 'Andhra'
    BHAR = 'BHAR', 'Bhar'


class GameRoundStatus(models.TextChoices):
    STARTED = 'STARTED', 'Started'
    RUNNING = 'RUNNING', 'Running'
    COMPLETED = 'COMPLETED', 'Completed'
    CANCELLED = 'CANCELLED', 'Cancelled'


class GameWinStatus(models.TextChoices):
    WIN = 'WIN', 'Win'
    LOSS = 'LOSS', 'Loss'
    PENDING = 'PENDING', 'Pending'


DEFAULT_COUNTDOWN_SECONDS = 20
MIN_COUNTDOWN_SECONDS = 5
MAX_COUNTDOWN_SECONDS = 20

MIN_BET_AMOUNT = Decimal('1.00')
MAX_BET_AMOUNT = Decimal('100000.00')

PAYOUT_MULTIPLIER = Decimal('2.00')  # 1:1 payout (bet 100 -> return 200 on win)

