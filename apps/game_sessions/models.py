import random
import string
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from apps.rooms.models import GameRoom, Room


def generate_unique_session_code(prefix="GS-", length=8):
    """
    Generates a unique, human-friendly alphanumeric session code.
    Excludes ambiguous characters (0, O, 1, I).
    """
    chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    while True:
        suffix = "".join(random.choices(chars, k=length))
        code = f"{prefix}{suffix}"
        if not GameSession.objects.filter(session_code=code).exists():
            return code


class GameSession(models.Model):
    """
    Maintains a single match / session instance.
    Supports multiple sessions for the same room over time (Requirement 10).
    """
    class Status(models.TextChoices):
        INITIALIZING = 'INITIALIZING', _('Initializing')
        PLAYING = 'PLAYING', _('Playing')
        COMPLETED = 'COMPLETED', _('Completed')
        CANCELLED = 'CANCELLED', _('Cancelled')
        DISRUPTED = 'DISRUPTED', _('Disrupted')
        # Backward-compatible choices
        FINISHED = 'FINISHED', _('Finished')
        ABORTED = 'ABORTED', _('Aborted')

    session_code = models.CharField(
        max_length=30,
        unique=True,
        db_index=True,
        blank=True,
        help_text="Unique game session identifier (e.g. GS-9X2Y4Z8K)"
    )
    game_room = models.ForeignKey(
        GameRoom,
        on_delete=models.CASCADE,
        related_name='sessions',
        null=True,
        blank=True,
        help_text="Platform GameRoom where this session is hosted"
    )
    room = models.ForeignKey(
        Room,
        on_delete=models.SET_NULL,
        related_name='legacy_sessions',
        null=True,
        blank=True,
        help_text="Optional legacy room reference"
    )
    session_number = models.PositiveIntegerField(
        default=1,
        help_text="Sequence index of this session within the room (1, 2, 3...)"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.INITIALIZING,
        db_index=True,
        help_text="Current session lifecycle status"
    )
    total_pot = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Total accumulated coin stake for this session"
    )
    platform_fee_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Platform commission rake % applied to the pot"
    )
    started_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Exact timestamp when match began"
    )
    ended_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Exact timestamp when match completed or was cancelled"
    )
    cancellation_reason = models.TextField(
        blank=True,
        default='',
        help_text="Explanation if the game session was cancelled or aborted"
    )
    is_settled = models.BooleanField(
        default=False,
        db_index=True,
        help_text="True if coin settlement has been completed for this session"
    )
    settled_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Exact timestamp when coin settlement was executed"
    )
    created_at = models.DateTimeField(default=timezone.now, help_text="Creation timestamp")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Game Session'
        verbose_name_plural = 'Game Sessions'
        indexes = [
            models.Index(fields=['game_room', 'status']),
            models.Index(fields=['session_code']),
        ]

    def __str__(self):
        code = self.session_code or f"Session #{self.id}"
        room_name = self.room_display_name
        return f"{code} ({room_name}) - [{self.status}]"

    def save(self, *args, **kwargs):
        if not self.session_code:
            self.session_code = generate_unique_session_code()
        super().save(*args, **kwargs)

    @property
    def room_display_name(self) -> str:
        if self.game_room:
            return self.game_room.name
        if self.room:
            return self.room.name
        return "Unknown Room"

    @property
    def game_title(self) -> str:
        if self.game_room and self.game_room.game:
            return self.game_room.game.title
        if self.room and self.room.game:
            return self.room.game.title
        return "Unknown Game"

    @property
    def participant_count(self) -> int:
        return self.participants.count()

    @property
    def active_participant_count(self) -> int:
        return self.participants.filter(
            status__in=[GameParticipant.Status.JOINED, GameParticipant.Status.ACTIVE, GameParticipant.Status.RECONNECTED]
        ).count()


class GameParticipant(models.Model):
    """
    Tracks participating users, entry coins, disconnects, and outcomes for a session.
    """
    class Status(models.TextChoices):
        JOINED = 'JOINED', _('Joined')
        ACTIVE = 'ACTIVE', _('Active')
        DISCONNECTED = 'DISCONNECTED', _('Disconnected')
        RECONNECTED = 'RECONNECTED', _('Reconnected')
        ELIMINATED = 'ELIMINATED', _('Eliminated')
        COMPLETED = 'COMPLETED', _('Completed')
        CANCELLED = 'CANCELLED', _('Cancelled')

    session = models.ForeignKey(
        GameSession,
        on_delete=models.CASCADE,
        related_name='participants',
        help_text="Game session this participant belongs to"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='game_participations',
        null=True,
        blank=True,
        help_text="User instance if human player; null if automated bot"
    )
    seat_number = models.PositiveIntegerField(
        default=1,
        help_text="Table seat number for this participant"
    )
    is_bot = models.BooleanField(
        default=False,
        help_text="Whether this participant is an AI bot"
    )
    bot_name = models.CharField(
        max_length=50,
        blank=True,
        default='',
        help_text="Display name for automated bot"
    )
    entry_coins = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Entry coins staked by the player for this session"
    )
    coins_bet = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Mirrored field for backward compatibility"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
        help_text="Current participant status in the session"
    )
    disconnected_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp of player disconnection"
    )
    reconnected_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp of player reconnection"
    )
    disconnection_reason = models.CharField(
        max_length=120,
        blank=True,
        default='',
        help_text="Reason for player disconnection"
    )
    is_winner = models.BooleanField(
        default=False,
        help_text="True if participant won the match"
    )
    rank = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Final finishing position (1 for winner)"
    )
    coins_won = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Net or gross coins awarded"
    )
    joined_at = models.DateTimeField(default=timezone.now, help_text="Time participant joined session")
    left_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['seat_number']
        verbose_name = 'Game Participant'
        verbose_name_plural = 'Game Participants'
        indexes = [
            models.Index(fields=['session', 'status']),
            models.Index(fields=['user', 'status']),
        ]

    def __str__(self):
        return f"{self.display_name} in Session {self.session.session_code} [{self.status}]"

    def save(self, *args, **kwargs):
        if self.entry_coins and not self.coins_bet:
            self.coins_bet = self.entry_coins
        elif self.coins_bet and not self.entry_coins:
            self.entry_coins = self.coins_bet
        super().save(*args, **kwargs)

    @property
    def display_name(self) -> str:
        if self.is_bot:
            return self.bot_name or f"Bot #{self.seat_number}"
        return self.user.username if self.user else "Guest Player"


# Alias for 100% backward compatibility
SessionParticipant = GameParticipant


class GameResult(models.Model):
    """
    Validates game completion and stores immutable outcome and coin settlements (Requirement 9).
    """
    class SettlementStatus(models.TextChoices):
        PENDING = 'PENDING', _('Pending Settlement')
        SETTLED = 'SETTLED', _('Settled')
        REFUNDED = 'REFUNDED', _('Refunded')
        FAILED = 'FAILED', _('Settlement Failed')

    session = models.OneToOneField(
        GameSession,
        on_delete=models.CASCADE,
        related_name='result',
        help_text="Session whose outcome is finalized here"
    )
    winner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='game_wins',
        help_text="Winning user (null if tie or cancellation)"
    )
    winning_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Gross total coin pot won"
    )
    platform_fee_collected = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Platform commission rake deducted from the pot"
    )
    net_payout = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Net coins credited to winner wallet after commission"
    )
    is_validated = models.BooleanField(
        default=True,
        help_text="Whether game completion passed backend integrity verification"
    )
    validated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='validated_game_results',
        help_text="Administrator or system process validating the result"
    )
    validation_hash = models.CharField(
        max_length=64,
        blank=True,
        default='',
        help_text="Cryptographic SHA256 audit digest of game completion"
    )
    settlement_status = models.CharField(
        max_length=20,
        choices=SettlementStatus.choices,
        default=SettlementStatus.PENDING,
        db_index=True,
        help_text="Coin settlement status"
    )
    settlement_reference = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
        db_index=True,
        help_text="Idempotency key / settlement transaction reference"
    )
    is_settled = models.BooleanField(
        default=False,
        db_index=True,
        help_text="True if coin transfers have completed"
    )
    settled_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp when settlement completed"
    )
    is_tie = models.BooleanField(
        default=False,
        help_text="True if match ended in a tie with split pot"
    )
    payout_breakdown = models.JSONField(
        default=dict,
        blank=True,
        help_text="Auditable ledger details of coin amounts debited/credited per participant"
    )
    result_summary = models.JSONField(
        default=dict,
        blank=True,
        help_text="Structured game outcome breakdown (player ranks, hands, scores)"
    )
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Game Result'
        verbose_name_plural = 'Game Results'

    def __str__(self):
        winner_name = self.winner.username if self.winner else "No Winner / Draw"
        return f"Result for {self.session.session_code}: Winner {winner_name} (Net: {self.net_payout})"
