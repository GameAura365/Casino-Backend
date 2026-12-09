"""
Lucky 7 Database Model.
"""
from decimal import Decimal
from django.conf import settings
from django.db import models
from core.models.base import BaseModel
from ..constants import Lucky7BetType, Lucky7WinStatus


class Lucky7Bet(BaseModel):
    """
    Stores a single Lucky 7 dice bet, rolled dice values, total, result, and payout.
    """
    bet_id = models.CharField(
        max_length=32,
        unique=True,
        db_index=True,
        verbose_name="Bet ID"
    )
    live_round = models.ForeignKey(
        'games.LiveGameRound',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='lucky7_bets',
        db_index=True,
        verbose_name="Shared Live Round"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='lucky7_bets',
        verbose_name="Player"
    )
    bet_type = models.CharField(
        max_length=20,
        choices=Lucky7BetType.choices,
        db_index=True,
        verbose_name="Bet Type"
    )
    bet_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Bet Amount"
    )
    dice_1 = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Dice 1")
    dice_2 = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Dice 2")
    total = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Dice Total")
    result = models.CharField(
        max_length=20,
        choices=Lucky7BetType.choices,
        null=True,
        blank=True,
        db_index=True,
        verbose_name="Winning Outcome"
    )
    win_status = models.CharField(
        max_length=20,
        choices=Lucky7WinStatus.choices,
        default=Lucky7WinStatus.PENDING,
        db_index=True,
        verbose_name="Win/Loss Status"
    )
    payout = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        verbose_name="Payout Credited"
    )

    class Meta:
        db_table = 'lucky_7_bets'
        verbose_name = 'Lucky 7 Bet'
        verbose_name_plural = 'Lucky 7 Bets'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.bet_id} - {self.user.username} - {self.bet_type} ({self.bet_amount}) -> {self.win_status}"

