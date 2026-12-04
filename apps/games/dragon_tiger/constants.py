"""
Dragon Tiger Constants and Configuration.
"""
from decimal import Decimal
from django.db import models


class DragonTigerSelection(models.TextChoices):
    DRAGON = 'DRAGON', 'Dragon'
    TIGER = 'TIGER', 'Tiger'
    TIE = 'TIE', 'Tie'


class DragonTigerRoundStatus(models.TextChoices):
    BETTING_OPEN = 'betting_open', 'Betting Open'
    DEALING = 'dealing', 'Dealing'
    COMPLETED = 'completed', 'Completed'
    CANCELLED = 'cancelled', 'Cancelled'


class DragonTigerRoomStatus(models.TextChoices):
    ACTIVE = 'active', 'Active'
    INACTIVE = 'inactive', 'Inactive'
    MAINTENANCE = 'maintenance', 'Maintenance'


class DragonTigerWinStatus(models.TextChoices):
    PENDING = 'pending', 'Pending'
    WIN = 'win', 'Win'
    LOSE = 'lose', 'Lose'
    REFUND = 'refund', 'Refund'


# Demo Outcome Pattern requested for testing and development:
# Round 1: User Wins -> Round 2: Bot Wins -> Round 3: Bot Wins -> Repeat
RESULT_SEQUENCE = [
    "WIN",
    "LOSE",
    "LOSE",
]

# Total payout multiplier:
# Dragon 1:1 -> 1x profit + 1x stake = 2.0x return
# Tiger 1:1  -> 1x profit + 1x stake = 2.0x return
# Tie 8:1    -> 8x profit + 1x stake = 9.0x return
PAYOUT_MULTIPLIERS = {
    DragonTigerSelection.DRAGON: Decimal('2.00'),
    DragonTigerSelection.TIGER: Decimal('2.00'),
    DragonTigerSelection.TIE: Decimal('9.00'),
}

DEFAULT_BETTING_SECONDS = 20
DEAL_NOW_COUNTDOWN_SECONDS = 2
MANAGER_DECLARE_WINDOW_SECONDS = 15
GAME_TIMER_SECONDS = 20
DECLARATION_LOCKOUT_SECONDS = 3
DEFAULT_MIN_BET = Decimal('10.00')
DEFAULT_MAX_BET = Decimal('50000.00')

