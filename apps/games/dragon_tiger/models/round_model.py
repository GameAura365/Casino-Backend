"""
Dragon Tiger Round Model.
"""
import math
from datetime import timedelta
from django.conf import settings
from django.db import models
from django.utils import timezone
from core.models.base import BaseModel
from ..constants import (
    DragonTigerRoundStatus,
    DragonTigerSelection,
    DEFAULT_BETTING_SECONDS,
    DEAL_NOW_COUNTDOWN_SECONDS,
    GAME_TIMER_SECONDS,
    DECLARATION_LOCKOUT_SECONDS,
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
    deal_now_started_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name="Deal Now Started At"
    )
    deal_now_duration_seconds = models.PositiveIntegerField(
        default=DEAL_NOW_COUNTDOWN_SECONDS,
        verbose_name="Deal Now Countdown Duration (Seconds)"
    )
    game_started_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name="18s Game Timer Started At"
    )
    game_duration_seconds = models.PositiveIntegerField(
        default=GAME_TIMER_SECONDS,
        verbose_name="Game Timer Duration (Seconds)"
    )
    declaration_deadline = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Result Declaration Deadline"
    )
    declaration_locked = models.BooleanField(
        default=False,
        verbose_name="Declaration Window Locked"
    )
    declared_result = models.CharField(
        max_length=20,
        blank=True,
        default='',
        verbose_name="Manager Declared Result"
    )
    declared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='declared_dragon_tiger_rounds',
        verbose_name="Declared By"
    )
    declared_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Declared At"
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

    def get_timer_state(self, now=None) -> dict:
        """
        Compute authoritative server-side timer and declaration window state.
        Declaration is allowed ONLY after the 2s Deal Now countdown finishes and
        while game_remaining_seconds > DECLARATION_LOCKOUT_SECONDS (2s).
        """
        now = now or timezone.now()
        if self.status == DragonTigerRoundStatus.COMPLETED:
            return {
                'phase': 'completed',
                'deal_now_remaining_seconds': 0,
                'game_remaining_seconds': 0,
                'can_declare_result': False,
                'declaration_remaining_seconds': 0,
                'declaration_status': 'DECLARED' if self.declared_result else 'CLOSED',
            }
        if self.status == DragonTigerRoundStatus.CANCELLED:
            return {
                'phase': 'cancelled',
                'deal_now_remaining_seconds': 0,
                'game_remaining_seconds': 0,
                'can_declare_result': False,
                'declaration_remaining_seconds': 0,
                'declaration_status': 'CLOSED',
            }

        if self.deal_now_started_at is not None:
            deal_end = self.deal_now_started_at + timedelta(seconds=self.deal_now_duration_seconds)
            if now < deal_end:
                deal_rem = min(
                    self.deal_now_duration_seconds,
                    max(1, math.ceil((deal_end - now).total_seconds())),
                )
                return {
                    'phase': 'deal_countdown',
                    'deal_now_remaining_seconds': deal_rem,
                    'game_remaining_seconds': self.game_duration_seconds,
                    'can_declare_result': False,
                    'declaration_remaining_seconds': max(0, self.game_duration_seconds - DECLARATION_LOCKOUT_SECONDS),
                    'declaration_status': 'WAITING',
                }

            effective_game_start = self.game_started_at or deal_end
            game_end = effective_game_start + timedelta(seconds=self.game_duration_seconds)
            game_rem = min(
                self.game_duration_seconds,
                max(0, math.ceil((game_end - now).total_seconds())),
            )
            within_deadline = (
                self.declaration_deadline is None or now <= self.declaration_deadline
            )
            can_declare = (
                not self.declared_result
                and not self.declaration_locked
                and game_rem > DECLARATION_LOCKOUT_SECONDS
                and within_deadline
            )
            decl_status = (
                'DECLARED'
                if self.declared_result
                else ('OPEN' if can_declare else 'CLOSED')
            )
            return {
                'phase': 'game_timer',
                'deal_now_remaining_seconds': 0,
                'game_remaining_seconds': game_rem,
                'can_declare_result': can_declare,
                'declaration_remaining_seconds': max(0, game_rem - DECLARATION_LOCKOUT_SECONDS),
                'declaration_status': decl_status,
            }

        return {
            'phase': 'betting',
            'deal_now_remaining_seconds': 0,
            'game_remaining_seconds': self.game_duration_seconds,
            'can_declare_result': False,
            'declaration_remaining_seconds': max(0, self.game_duration_seconds - DECLARATION_LOCKOUT_SECONDS),
            'declaration_status': 'WAITING',
        }

    def __str__(self):
        return f"Round {self.round_number} ({self.status}) - Result: {self.result}"

