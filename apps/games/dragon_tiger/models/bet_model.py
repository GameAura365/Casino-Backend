"""
Dragon Tiger Bet Model.
"""
from decimal import Decimal
from django.conf import settings
from django.db import models
from core.models.base import BaseModel
from ..constants import DragonTigerSelection, DragonTigerWinStatus
from .round_model import DragonTigerRound


class DragonTigerBet(BaseModel):
    """
    Player bet placed on Dragon, Tiger, or Tie in a specific game round.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='dragon_tiger_bets',
        verbose_name="Player"
    )
    round = models.ForeignKey(
        DragonTigerRound,
        on_delete=models.CASCADE,
        related_name='bets',
        verbose_name="Game Round"
    )
    selection = models.CharField(
        max_length=20,
        choices=DragonTigerSelection.choices,
        db_index=True,
        verbose_name="Chosen Side"
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Bet Amount"
    )
    payout = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        verbose_name="Payout Credited"
    )
    win_status = models.CharField(
        max_length=20,
        choices=DragonTigerWinStatus.choices,
        default=DragonTigerWinStatus.PENDING,
        db_index=True,
        verbose_name="Win/Loss Status"
    )
    client_request_id = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        db_index=True,
        verbose_name="Client Idempotency Key"
    )

    class Meta:
        db_table = 'dragon_tiger_bets'
        verbose_name = 'Dragon Tiger Bet'
        verbose_name_plural = 'Dragon Tiger Bets'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['round', 'win_status'], name='dt_bet_round_status_idx'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'round', 'client_request_id'],
                name='uniq_dt_bet_user_round_req',
            ),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.selection} ({self.amount}) - {self.win_status}"

