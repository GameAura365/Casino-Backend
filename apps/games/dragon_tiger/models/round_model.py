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
    MANAGER_DECLARE_WINDOW_SECONDS,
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
    live_round = models.ForeignKey(
        'games.LiveGameRound',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='dragon_tiger_rounds',
        db_index=True,
        verbose_name="Shared Live Round",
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
        if self.live_round_id:
            state = self.live_round.get_timer_state()
            return int(state.get('betting_remaining_seconds', 0))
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
        Compute authoritative server-side timer and declaration window state:
        - User Game Room runs 20 seconds from deal_now_started_at.
        - After a 2-second start delay (deal_now_duration_seconds), round becomes
          visible in Casino Manager Panel and opens for a 15-second declaration window
          (elapsed 2s .. 17s; declaration_deadline = deal_now_started_at + 17s).
        - After 17s (final 3 seconds), declaration is locked until settlement at 20s.
        """
        now = now or timezone.now()
        if self.live_round_id:
            return self._shared_timer_state(now=now)
        if self.status == DragonTigerRoundStatus.COMPLETED:
            return {
                'phase': 'completed',
                'visible_in_manager': True,
                'deal_now_remaining_seconds': 0,
                'user_remaining_seconds': 0,
                'game_remaining_seconds': 0,
                'manager_remaining_seconds': 0,
                'can_declare_result': False,
                'declaration_remaining_seconds': 0,
                'declaration_status': 'DECLARED' if self.declared_result else 'CLOSED',
            }
        if self.status == DragonTigerRoundStatus.CANCELLED:
            return {
                'phase': 'cancelled',
                'visible_in_manager': False,
                'deal_now_remaining_seconds': 0,
                'user_remaining_seconds': 0,
                'game_remaining_seconds': 0,
                'manager_remaining_seconds': 0,
                'can_declare_result': False,
                'declaration_remaining_seconds': 0,
                'declaration_status': 'CLOSED',
            }

        if self.deal_now_started_at is not None:
            delay_secs = self.deal_now_duration_seconds or DEAL_NOW_COUNTDOWN_SECONDS
            user_total_secs = self.game_duration_seconds or GAME_TIMER_SECONDS
            deal_end = self.deal_now_started_at + timedelta(seconds=delay_secs)
            user_end = self.deal_now_started_at + timedelta(seconds=user_total_secs)
            decl_end = self.declaration_deadline or (deal_end + timedelta(seconds=MANAGER_DECLARE_WINDOW_SECONDS))

            user_rem = min(user_total_secs, max(0, math.ceil((user_end - now).total_seconds())))

            if now < deal_end:
                deal_rem = min(delay_secs, max(1, math.ceil((deal_end - now).total_seconds())))
                return {
                    'phase': 'deal_countdown',
                    'visible_in_manager': False,
                    'deal_now_remaining_seconds': deal_rem,
                    'user_remaining_seconds': user_rem,
                    'game_remaining_seconds': user_rem,
                    'manager_remaining_seconds': MANAGER_DECLARE_WINDOW_SECONDS,
                    'can_declare_result': False,
                    'declaration_remaining_seconds': MANAGER_DECLARE_WINDOW_SECONDS,
                    'declaration_status': 'WAITING',
                }

            mgr_rem = min(
                MANAGER_DECLARE_WINDOW_SECONDS,
                max(0, math.ceil((decl_end - now).total_seconds())),
            )
            can_declare = (
                not self.declared_result
                and not self.declaration_locked
                and mgr_rem > 0
                and now <= decl_end
            )
            decl_status = (
                'DECLARED'
                if self.declared_result
                else ('OPEN' if can_declare else 'CLOSED')
            )
            return {
                'phase': 'game_timer',
                'visible_in_manager': True,
                'deal_now_remaining_seconds': 0,
                'user_remaining_seconds': user_rem,
                'game_remaining_seconds': user_rem,
                'manager_remaining_seconds': mgr_rem,
                'can_declare_result': can_declare,
                'declaration_remaining_seconds': mgr_rem,
                'declaration_status': decl_status,
            }

        return {
            'phase': 'betting',
            'visible_in_manager': False,
            'deal_now_remaining_seconds': 0,
            'user_remaining_seconds': self.game_duration_seconds,
            'game_remaining_seconds': self.game_duration_seconds,
            'manager_remaining_seconds': MANAGER_DECLARE_WINDOW_SECONDS,
            'can_declare_result': False,
            'declaration_remaining_seconds': MANAGER_DECLARE_WINDOW_SECONDS,
            'declaration_status': 'WAITING',
        }

    def _shared_timer_state(self, now=None) -> dict:
        """Map the owning ``LiveGameRound`` schedule (20s / 10s / 30s)."""
        now = now or timezone.now()
        lr = self.live_round
        state = lr.get_timer_state(now=now)
        betting_open = bool(state.get('betting_open'))
        can_declare = bool(state.get('can_declare'))
        if lr.status == lr.Status.COMPLETED:
            phase = 'completed'
        elif lr.status == lr.Status.CANCELLED:
            phase = 'cancelled'
        elif betting_open:
            phase = 'betting'
        elif can_declare:
            phase = 'declaration'
        else:
            phase = 'result'
        user_rem = (
            state.get('betting_remaining_seconds', 0)
            if betting_open
            else state.get('round_remaining_seconds', 0)
        )
        return {
            'phase': phase,
            'visible_in_manager': True,
            'deal_now_remaining_seconds': 0,
            'betting_remaining_seconds': state.get('betting_remaining_seconds', 0),
            'user_remaining_seconds': user_rem,
            'game_remaining_seconds': user_rem,
            'manager_remaining_seconds': state.get('declaration_remaining_seconds', 0),
            'can_declare_result': can_declare,
            'declaration_remaining_seconds': state.get('declaration_remaining_seconds', 0),
            'declaration_status': state.get('declaration_status', 'CLOSED'),
        }

    def __str__(self):
        return f"Round {self.round_number} ({self.status}) - Result: {self.result}"

