"""
Dragon Tiger Round Model.
"""
from datetime import timedelta
from django.db import models
from django.utils import timezone
from core.models.base import BaseModel
from ..constants import (
    DragonTigerRoundStatus,
    DragonTigerSelection,
    DEFAULT_BETTING_SECONDS,
)
from .room_model import DragonTigerRoom


class DragonTigerRound(BaseModel):
    """
    Individual round / deal inside a Dragon Tiger Room.
    Tracks betting window, card outcome, settlement status, and demo sequence outcome.
    """
    room = models.ForeignKey(
        DragonTigerRoom,
        on_delete=models.CASCADE,
        related_name='rounds',
        verbose_name="Game Room"
    )
    round_number = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        verbose_name="Round Identifier"
    )
    status = models.CharField(
        max_length=20,
        choices=DragonTigerRoundStatus.choices,
        default=DragonTigerRoundStatus.BETTING_OPEN,
        db_index=True,
        verbose_name="Round Status"
    )
    result = models.CharField(
        max_length=20,
        default='PENDING',
        db_index=True,
        verbose_name="Winning Selection"
    )
    dragon_card = models.JSONField(
        null=True,
        blank=True,
        verbose_name="Dragon Card Details"
    )
    tiger_card = models.JSONField(
        null=True,
        blank=True,
        verbose_name="Tiger Card Details"
    )
    sequence_outcome = models.CharField(
        max_length=20,
        blank=True,
        default="",
        verbose_name="Demo Sequence Target (WIN/LOSE)"
    )
    betting_duration_seconds = models.PositiveIntegerField(
        default=DEFAULT_BETTING_SECONDS,
        verbose_name="Betting Window Duration (Seconds)"
    )
    started_at = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        verbose_name="Round Started At"
    )
    completed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Round Settled At"
    )

    class Meta:
        db_table = 'dragon_tiger_rounds'
        verbose_name = 'Dragon Tiger Round'
        verbose_name_plural = 'Dragon Tiger Rounds'
        ordering = ['-created_at']

    @property
    def remaining_time(self) -> int:
        """Returns seconds remaining in current betting window (0 if expired)."""
        if self.status != DragonTigerRoundStatus.BETTING_OPEN:
            return 0
        now = timezone.now()
        closing_time = self.started_at + timedelta(seconds=self.betting_duration_seconds)
        rem = int((closing_time - now).total_seconds())
        return max(0, rem)

    @property
    def is_betting_open(self) -> bool:
        """True if round status is betting_open."""
        return self.status == DragonTigerRoundStatus.BETTING_OPEN

    def __str__(self):
        return f"Round {self.round_number} ({self.status}) - Result: {self.result}"

