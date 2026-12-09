"""
Models for the shared casino round cycle, the unified 10-Round Bot/User win
pattern and the admin result override window.

Dragon Tiger, Andhra Bhar and Lucky 7 use the shared cycle via
:class:`LiveGameRound` (Teen Patti keeps its legacy table flow):

* ``betting_started_at``     - the moment a player pressed "Deal Now" (t = 0).
* ``betting_closes_at``      - t + 20s; no further joins or bets are accepted.
* ``declaration_deadline``   - t + 35s; the manager may declare during the
                               15 second window from t = 20s to t = 35s,
                               otherwise the round auto-settles.
* ``round_ends_at``          - t + 35s; the result stays on screen until here.

The 10-round pattern / admin override models below are kept for legacy rounds
that predate the shared cycle.
"""
import math
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone


class GamePatternCounter(models.Model):
    """Tracks the per-game round counter for the 10-round Bot/User win cycle."""
    game_type = models.CharField(max_length=32, unique=True, db_index=True)
    round_counter = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'game_pattern_counters'

    def __str__(self):
        return f"{self.game_type}: round {self.round_counter}"


class AdminRoundOverride(models.Model):
    """
    Tracks a live game round during its 15-second Admin Result Override window.
    If Admin declares `admin_result` before settlement, that result is used;
    otherwise settlement falls back to the 10-round Bot/User win pattern.
    """
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending Admin/Auto'
        DECLARED = 'DECLARED', 'Declared by Admin'
        SETTLED = 'SETTLED', 'Settled'

    game_type = models.CharField(max_length=32, db_index=True)
    round_id = models.CharField(max_length=64, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='admin_round_overrides',
    )
    user_selection = models.CharField(max_length=32, blank=True, default='')
    bet_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    admin_result = models.CharField(max_length=32, blank=True, default='')
    resolved_result = models.CharField(max_length=32, blank=True, default='')
    outcome_source = models.CharField(max_length=24, default='PENDING')
    declared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )
    window_expires_at = models.DateTimeField()
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'admin_round_overrides'
        unique_together = [('game_type', 'round_id')]
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'window_expires_at']),
        ]

    def __str__(self):
        return f"{self.game_type} #{self.round_id} [{self.status}]"


# ---------------------------------------------------------------------------
# Shared 20s betting / 15s declaration / 35s round cycle
# ---------------------------------------------------------------------------

BETTING_WINDOW_SECONDS = 20
# The manager may only declare during t = 20s .. t = 35s (a 15 second window),
# which ends when the round finishes at 35s.
DECLARATION_WINDOW_SECONDS = 15
ROUND_TOTAL_SECONDS = 35


class LiveGameRound(models.Model):
    """
    A single shared round for Andhra Bhar, Lucky 7 or Teen Patti.

    Every player who presses "Deal Now" while the betting window is open joins
    this row (their per-player bet row points back to it).  The winner is the
    side with the smallest total stake, unless a manager/administrator declares
    a result before the declaration deadline.
    """

    class GameType(models.TextChoices):
        ANDHRA_BHAR = 'ANDHRA_BHAR', 'Andhra Bhar'
        LUCKY_7 = 'LUCKY_7', 'Lucky 7'
        DRAGON_TIGER = 'DRAGON_TIGER', 'Dragon Tiger'
        # Retained for backwards compatibility only; Teen Patti uses its legacy
        # table flow and any leftover shared TP round is cancelled on settlement.
        TEENPATTI = 'TEENPATTI', 'Teen Patti'

    class Status(models.TextChoices):
        BETTING_OPEN = 'BETTING_OPEN', 'Betting Open'
        DECLARATION = 'DECLARATION', 'Declaration Window'
        COMPLETED = 'COMPLETED', 'Completed'
        CANCELLED = 'CANCELLED', 'Cancelled'

    game_type = models.CharField(
        max_length=20, choices=GameType.choices, db_index=True,
        verbose_name="Game Type",
    )
    round_id = models.CharField(
        max_length=64, unique=True, db_index=True,
        verbose_name="Round Identifier",
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.BETTING_OPEN,
        db_index=True, verbose_name="Round Status",
    )
    betting_started_at = models.DateTimeField(
        default=timezone.now, db_index=True, verbose_name="Deal Now Time",
    )
    betting_closes_at = models.DateTimeField(
        db_index=True, verbose_name="Betting Closes At",
    )
    declaration_deadline = models.DateTimeField(
        db_index=True, verbose_name="Declaration Deadline",
    )
    round_ends_at = models.DateTimeField(
        db_index=True, verbose_name="Round Ends At",
    )
    winning_side = models.CharField(
        max_length=64, blank=True, default='', db_index=True,
        verbose_name="Winning Side",
    )
    outcome_source = models.CharField(
        max_length=24, blank=True, default='',
        verbose_name="Outcome Source",
    )
    declared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='declared_live_rounds',
        verbose_name="Declared By",
    )
    declared_at = models.DateTimeField(null=True, blank=True, verbose_name="Declared At")
    settled_at = models.DateTimeField(null=True, blank=True, verbose_name="Settled At")
    metadata = models.JSONField(default=dict, blank=True, verbose_name="Metadata")

    class Meta:
        db_table = 'live_game_rounds'
        ordering = ['-betting_started_at', '-id']
        indexes = [
            models.Index(fields=['game_type', 'status', 'betting_started_at']),
        ]

    def __str__(self):
        return f"{self.game_type} {self.round_id} [{self.status}]"

    @classmethod
    def create_for_game(cls, game_type: str, now=None) -> 'LiveGameRound':
        """Create a fresh round with the fixed 20/15/35 second schedule."""
        now = now or timezone.now()
        import uuid
        prefix = {
            cls.GameType.ANDHRA_BHAR: 'AB',
            cls.GameType.LUCKY_7: 'L7',
            cls.GameType.DRAGON_TIGER: 'DT',
            cls.GameType.TEENPATTI: 'TP',
        }.get(game_type, 'GM')
        round_id = f"{prefix}-{now.strftime('%y%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
        return cls.objects.create(
            game_type=game_type,
            round_id=round_id,
            status=cls.Status.BETTING_OPEN,
            betting_started_at=now,
            betting_closes_at=now + timedelta(seconds=BETTING_WINDOW_SECONDS),
            declaration_deadline=now + timedelta(seconds=ROUND_TOTAL_SECONDS),
            round_ends_at=now + timedelta(seconds=ROUND_TOTAL_SECONDS),
        )

    @property
    def is_betting_open(self) -> bool:
        return (
            self.status == self.Status.BETTING_OPEN
            and timezone.now() < self.betting_closes_at
        )

    def get_timer_state(self, now=None) -> dict:
        """Return authoritative countdowns for the player and manager UIs."""
        now = now or timezone.now()
        if self.status in (self.Status.COMPLETED, self.Status.CANCELLED):
            return {
                'phase': 'RESULT',
                'status': self.status,
                'betting_open': False,
                'betting_remaining_seconds': 0,
                'manager_remaining_seconds': 0,
                'declaration_remaining_seconds': 0,
                'round_remaining_seconds': max(
                    0, math.ceil((self.round_ends_at - now).total_seconds())
                ),
                'can_declare': False,
                'declaration_status': 'DECLARED' if self.winning_side else 'CLOSED',
            }

        betting_rem = max(0, math.ceil((self.betting_closes_at - now).total_seconds()))
        decl_rem = max(0, math.ceil((self.declaration_deadline - now).total_seconds()))
        round_rem = max(0, math.ceil((self.round_ends_at - now).total_seconds()))
        betting_open = self.status == self.Status.BETTING_OPEN and betting_rem > 0
        # Declarations are only accepted after betting closes (t = 20s) and
        # before the deadline (t = 35s).
        can_declare = (
            self.status != self.Status.COMPLETED
            and not betting_open
            and decl_rem > 0
            and not self.winning_side
        )
        return {
            'phase': 'BETTING' if betting_open else ('DECLARATION' if decl_rem > 0 else 'RESULT'),
            'status': self.status,
            'betting_open': betting_open,
            'betting_remaining_seconds': betting_rem,
            'manager_remaining_seconds': decl_rem,
            'declaration_remaining_seconds': decl_rem,
            'round_remaining_seconds': round_rem,
            'can_declare': can_declare,
            'declaration_status': (
                'DECLARED' if self.winning_side else ('OPEN' if can_declare else 'CLOSED')
            ),
        }

    VALID_SIDES_BY_GAME_TYPE = {
        GameType.ANDHRA_BHAR: ('ANDHRA', 'BHAR'),
        GameType.LUCKY_7: ('BELOW_7', 'ABOVE_7', 'EXACT_7'),
        GameType.DRAGON_TIGER: ('DRAGON', 'TIGER', 'TIE'),
    }

    @classmethod
    def pick_least_total_side(cls, totals: dict, counts: dict = None, game_type: str = None) -> str:
        """
        Winner is the side with the smallest total stake across ALL sides of the
        game (including opposing sides with 0 coins when at least one bet exists).
        Ties are broken by fewest individual bets, then side priority / name.
        Returns '' if no positive bets were placed anywhere.
        """
        counts = counts or {}
        ordered_sides = cls.VALID_SIDES_BY_GAME_TYPE.get(game_type, ())
        order_rank = {side: idx for idx, side in enumerate(ordered_sides)}
        merged = {side: Decimal('0.00') for side in ordered_sides}
        for side, total in (totals or {}).items():
            merged[side] = Decimal(str(total or 0))
        if not merged or all(val <= Decimal('0.00') for val in merged.values()):
            return ''
        return min(
            merged.keys(),
            key=lambda side: (merged[side], counts.get(side, 0), order_rank.get(side, 999), side),
        )

