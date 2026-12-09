"""
Andhra Bhar Game Models.
"""
from decimal import Decimal
from datetime import timedelta
from django.conf import settings
from django.db import models
from django.utils import timezone
from core.models.base import BaseModel
from ..constants import (
    AndhraBharSelection,
    GameRoundStatus,
    DEFAULT_COUNTDOWN_SECONDS,
)


class AndhraBharGameRound(BaseModel):
    """
    Andhra Bhar Game Round model.
    Tracks player selection, bet amount, countdown timer, cards, and settlement.
    """
    game_id = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        verbose_name="Game Identifier"
    )
    live_round = models.ForeignKey(
        'games.LiveGameRound',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='andhra_bhar_bets',
        db_index=True,
        verbose_name="Shared Live Round"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='andhra_bhar_rounds',
        verbose_name="Player"
    )
    selected_side = models.CharField(
        max_length=16,
        choices=AndhraBharSelection.choices,
        db_index=True,
        verbose_name="Selected Side (Andhra / Bhar)"
    )
    bet_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        verbose_name="Bet Amount"
    )
    start_time = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        verbose_name="Start Time"
    )
    end_time = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="End Time"
    )
    result = models.CharField(
        max_length=16,
        default='PENDING',
        db_index=True,
        verbose_name="Result (ANDHRA / BHAR / PENDING)"
    )
    game_status = models.CharField(
        max_length=16,
        choices=GameRoundStatus.choices,
        default=GameRoundStatus.STARTED,
        db_index=True,
        verbose_name="Game Status"
    )
    payout_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        verbose_name="Payout Amount"
    )
    countdown_seconds = models.PositiveIntegerField(
        default=DEFAULT_COUNTDOWN_SECONDS,
        verbose_name="Countdown Duration (Seconds)"
    )

    # Detailed card audit and visual metadata
    joker_card = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="Joker Card Details"
    )
    winning_card = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="Winning Card Details"
    )
    andhra_cards = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Cards Dealt to Andhra"
    )
    bhar_cards = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Cards Dealt to Bhar"
    )

    class Meta:
        db_table = 'andhra_bhar_gameround'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['game_id']),
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['game_status']),
        ]

    def __str__(self):
        return f"{self.game_id} | {self.user.username} | {self.selected_side} | ₹{self.bet_amount} | {self.game_status}"

    @property
    def remaining_time(self) -> int:
        """Calculates remaining seconds in the live countdown window."""
        if self.game_status == GameRoundStatus.COMPLETED or self.end_time:
            return 0
        elapsed = (timezone.now() - self.start_time).total_seconds()
        remaining = int(self.countdown_seconds - elapsed)
        return max(0, remaining)

    @property
    def is_expired(self) -> bool:
        """Returns True if the countdown window has reached 0."""
        return self.remaining_time <= 0

