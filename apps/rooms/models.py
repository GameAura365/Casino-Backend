import random
import string
from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _
from apps.games.models import Game


def generate_unique_room_code(prefix="RM-", length=6):
    """
    Generates a unique, human-friendly alphanumeric room code.
    Excludes ambiguous characters (0, O, 1, I).
    """
    chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    while True:
        suffix = "".join(random.choices(chars, k=length))
        code = f"{prefix}{suffix}"
        if not Room.objects.filter(room_code=code).exists():
            return code


class Room(models.Model):
    class Status(models.TextChoices):
        WAITING = 'WAITING', _('Waiting for Players')
        IN_PROGRESS = 'IN_PROGRESS', _('Game in Progress')
        COMPLETED = 'COMPLETED', _('Game Completed')
        CANCELLED = 'CANCELLED', _('Cancelled')

    room_code = models.CharField(
        max_length=20,
        unique=True,
        db_index=True,
        blank=True,
        help_text="Unique invite/match code (e.g. RM-9X2Y4Z)"
    )
    name = models.CharField(
        max_length=120,
        blank=True,
        help_text="Custom name or title for the room (e.g. 'Rahul High Stakes Table')"
    )
    game = models.ForeignKey(
        Game,
        on_delete=models.CASCADE,
        related_name='rooms',
        help_text="The game being played in this room"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='hosted_rooms',
        help_text="The user/player who created and hosts this room"
    )
    entry_fee_coins = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('10.00'),
        help_text="Required coin stake to enter this room"
    )
    prize_pool_coins = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Total accumulated coin pot across active participants"
    )
    platform_fee_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('2.50'),
        help_text="Platform commission rake % snapshotted from Game"
    )
    status = models.CharField(
        max_length=15,
        choices=Status.choices,
        default=Status.WAITING,
        db_index=True
    )
    min_players = models.PositiveIntegerField(
        default=2,
        help_text="Minimum players required to start the match"
    )
    max_players = models.PositiveIntegerField(
        default=6,
        help_text="Maximum allowed players in this room"
    )
    current_players_count = models.PositiveIntegerField(
        default=1,
        help_text="Cached count of active joined participants"
    )
    is_private = models.BooleanField(
        default=False,
        db_index=True,
        help_text="If True, room is hidden from public lobby and requires room code or password to join"
    )
    password = models.CharField(
        max_length=50,
        blank=True,
        default='',
        help_text="Optional password/PIN for private tables"
    )
    custom_rules = models.JSONField(
        default=dict,
        blank=True,
        help_text="Host-configured game options (turn timeouts, card packs, round limit)"
    )
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Game Room'
        verbose_name_plural = 'Game Rooms'
        constraints = [
            models.CheckConstraint(
                check=models.Q(entry_fee_coins__gte=0),
                name='check_room_entry_fee_non_negative'
            ),
            models.CheckConstraint(
                check=models.Q(min_players__gte=2),
                name='check_room_min_players_valid'
            ),
            models.CheckConstraint(
                check=models.Q(max_players__gte=models.F('min_players')),
                name='check_room_max_players_gte_min'
            ),
        ]

    def __str__(self):
        return f"{self.game.title} Room ({self.room_code}) - {self.status}"

    def clean(self):
        super().clean()
        if not self.room_code:
            self.room_code = generate_unique_room_code()
        if self.min_players < 2:
            raise ValidationError({'min_players': "Minimum players cannot be less than 2."})
        if self.max_players < self.min_players:
            raise ValidationError({'max_players': "Maximum players must be greater than or equal to minimum players."})
        if self.entry_fee_coins < Decimal('0.00'):
            raise ValidationError({'entry_fee_coins': "Entry fee cannot be negative."})

    def save(self, *args, **kwargs):
        if not self.room_code:
            self.room_code = generate_unique_room_code()
        if not self.name and self.game_id:
            self.name = f"{self.game.title} Table"
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def net_prize_pool(self):
        """Total pot minus platform commission."""
        commission = (self.prize_pool_coins * self.platform_fee_percent) / Decimal('100.00')
        return (self.prize_pool_coins - commission).quantize(Decimal('0.01'))

    @property
    def is_full(self):
        return self.current_players_count >= self.max_players

    @property
    def can_start(self):
        return self.status == self.Status.WAITING and self.current_players_count >= self.min_players


class RoomParticipant(models.Model):
    class Status(models.TextChoices):
        JOINED = 'JOINED', _('Joined')
        READY = 'READY', _('Ready')
        PLAYING = 'PLAYING', _('Playing')
        LEFT = 'LEFT', _('Left')

    room = models.ForeignKey(
        Room,
        on_delete=models.CASCADE,
        related_name='participants'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='room_participations'
    )
    seat_number = models.PositiveIntegerField(
        help_text="Assigned seat index around the table (1 to max_players)"
    )
    is_host = models.BooleanField(
        default=False,
        help_text="True if this participant created the room"
    )
    is_ready = models.BooleanField(
        default=False,
        help_text="Player readiness flag"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.JOINED,
        db_index=True
    )
    coins_locked = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Coins locked from user wallet as table stake"
    )
    joined_at = models.DateTimeField(auto_now_add=True)
    left_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['seat_number']
        verbose_name = 'Room Participant'
        verbose_name_plural = 'Room Participants'
        indexes = [
            models.Index(fields=['room', 'status']),
            models.Index(fields=['user', 'status']),
        ]

    def __str__(self):
        return f"{self.user.username} (Seat {self.seat_number}) in Room {self.room.room_code}"


# ============================================================================
# Admin Managed Game Rooms, Bot Configurations & Seated Players
# ============================================================================

def generate_unique_gameroom_code(prefix="GR-", length=6):
    """
    Generates a unique, human-friendly alphanumeric room code for platform GameRooms.
    """
    chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    while True:
        suffix = "".join(random.choices(chars, k=length))
        code = f"{prefix}{suffix}"
        if not GameRoom.objects.filter(room_code=code).exists():
            return code


class GameRoom(models.Model):
    """
    1. Admin created and managed multiplayer platform rooms.
    Supports fixed capacity, min/max entry stake limits, and bot automation.
    """
    class Status(models.TextChoices):
        ACTIVE = 'ACTIVE', _('Active')
        INACTIVE = 'INACTIVE', _('Inactive')
        MAINTENANCE = 'MAINTENANCE', _('Under Maintenance')

    class MatchStatus(models.TextChoices):
        WAITING = 'WAITING', _('Waiting for Players')
        PLAYING = 'PLAYING', _('Match in Progress')
        COMPLETED = 'COMPLETED', _('Match Completed')
        CANCELLED = 'CANCELLED', _('Cancelled')

    game = models.ForeignKey(
        Game,
        on_delete=models.CASCADE,
        related_name='game_rooms',
        help_text="The game to which this room belongs"
    )
    name = models.CharField(
        max_length=120,
        db_index=True,
        help_text="Room name (e.g. 'Teen Patti Novice 1', 'VIP High Stakes')"
    )
    room_code = models.CharField(
        max_length=20,
        unique=True,
        db_index=True,
        blank=True,
        help_text="Unique room identifier code"
    )
    description = models.TextField(
        blank=True,
        help_text="Room description or custom guidelines"
    )
    min_entry_coins = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('10.00'),
        help_text="Minimum coins required to enter this room"
    )
    max_entry_coins = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('5000.00'),
        help_text="Maximum coin stake allowed in this room"
    )
    entry_fee_coins = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('10.00'),
        help_text="Standard/suggested table entry stake"
    )
    min_players = models.PositiveIntegerField(
        default=2,
        help_text="Minimum players needed to start match"
    )
    max_players = models.PositiveIntegerField(
        default=6,
        help_text="Maximum player capacity for the room"
    )
    is_active = models.BooleanField(
        default=True,
        db_index=True,
        help_text="Master toggle for player visibility and room participation"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True
    )
    match_status = models.CharField(
        max_length=20,
        choices=MatchStatus.choices,
        default=MatchStatus.WAITING,
        db_index=True,
        help_text="Lifecycle state of the current match in this room"
    )
    custom_rules = models.JSONField(
        default=dict,
        blank=True,
        help_text="Room specific rules and options"
    )
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_game_rooms',
        help_text="Platform administrator who configured this room"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Platform Game Room'
        verbose_name_plural = 'Platform Game Rooms'
        constraints = [
            models.UniqueConstraint(
                fields=['game', 'name'],
                name='unique_game_room_name_per_game'
            ),
            models.CheckConstraint(
                check=models.Q(min_entry_coins__gt=0),
                name='check_gameroom_min_entry_positive'
            ),
            models.CheckConstraint(
                check=models.Q(max_entry_coins__gte=models.F('min_entry_coins')),
                name='check_gameroom_max_entry_gte_min'
            ),
            models.CheckConstraint(
                check=models.Q(min_players__gte=2),
                name='check_gameroom_min_players_gte_2'
            ),
            models.CheckConstraint(
                check=models.Q(max_players__gte=models.F('min_players')),
                name='check_gameroom_max_players_gte_min'
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.game.title}) - [{self.status}]"

    def clean(self):
        super().clean()
        if not self.room_code:
            self.room_code = generate_unique_gameroom_code()

        # Minimum / Maximum coins checks
        if self.min_entry_coins <= Decimal('0.00'):
            raise ValidationError({'min_entry_coins': "Minimum entry coins must be greater than zero."})
        if self.max_entry_coins < self.min_entry_coins:
            raise ValidationError({'max_entry_coins': "Maximum entry coins must be greater than or equal to minimum entry coins."})

        # Validate against game limits if game is assigned
        if self.game_id and hasattr(self, 'game') and self.game:
            if self.min_entry_coins < self.game.min_entry_coins:
                raise ValidationError({
                    'min_entry_coins': f"Minimum entry coins cannot be lower than game minimum of {self.game.min_entry_coins}."
                })
            if self.max_entry_coins > self.game.max_entry_coins:
                raise ValidationError({
                    'max_entry_coins': f"Maximum entry coins cannot exceed game maximum of {self.game.max_entry_coins}."
                })

            # Validate player capacity against game
            if self.min_players < self.game.min_players:
                raise ValidationError({
                    'min_players': f"Minimum players cannot be less than game minimum of {self.game.min_players}."
                })
            if self.max_players > self.game.max_players:
                raise ValidationError({
                    'max_players': f"Maximum players cannot exceed game capacity of {self.game.max_players}."
                })
            if self.game.supported_player_counts and self.max_players not in self.game.supported_player_counts:
                raise ValidationError({
                    'max_players': f"Capacity {self.max_players} is not in game's supported player counts {self.game.supported_player_counts}."
                })

            # Validate active room status against game status
            if (self.is_active or self.status == self.Status.ACTIVE) and (not self.game.is_active or self.game.status != 'ACTIVE'):
                raise ValidationError({
                    'status': f"Cannot activate room because game '{self.game.title}' is currently under maintenance or inactive."
                })

        if self.min_players < 2:
            raise ValidationError({'min_players': "Minimum players must be at least 2."})
        if self.max_players < self.min_players:
            raise ValidationError({'max_players': "Maximum players cannot be less than minimum players."})

    def save(self, *args, **kwargs):
        if not self.room_code:
            self.room_code = generate_unique_gameroom_code()
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def current_players_count(self) -> int:
        return self.players.filter(status__in=['ACTIVE', 'WAITING', 'READY']).count()

    @property
    def current_human_count(self) -> int:
        return self.players.filter(status__in=['ACTIVE', 'WAITING', 'READY'], is_bot=False).count()

    @property
    def current_bot_count(self) -> int:
        return self.players.filter(status__in=['ACTIVE', 'WAITING', 'READY'], is_bot=True).count()

    @property
    def configured_bot_count(self) -> int:
        if hasattr(self, 'bot_config') and self.bot_config:
            return self.bot_config.bot_count
        return 0

    @property
    def available_seats(self) -> int:
        return max(0, self.max_players - self.current_players_count)

    @property
    def is_full(self) -> bool:
        return self.current_players_count >= self.max_players

    @property
    def can_start(self) -> bool:
        return (
            self.status == self.Status.ACTIVE and
            self.match_status == self.MatchStatus.WAITING and
            self.current_players_count >= self.min_players
        )


class RoomBotConfiguration(models.Model):
    """
    5. Bot configuration for platform GameRooms.
    Controls automated AI players, difficulty, and join timings.
    """
    class Difficulty(models.TextChoices):
        EASY = 'EASY', _('Easy')
        MEDIUM = 'MEDIUM', _('Medium')
        HARD = 'HARD', _('Hard')
        SMART = 'SMART', _('Smart AI')

    room = models.OneToOneField(
        GameRoom,
        on_delete=models.CASCADE,
        related_name='bot_config',
        help_text="The game room this bot configuration applies to"
    )
    bot_count = models.PositiveIntegerField(
        default=0,
        help_text="Number of automated AI bot players configured for this room"
    )
    is_bot_allowed = models.BooleanField(
        default=True,
        help_text="Whether bots are permitted in this room"
    )
    bot_difficulty = models.CharField(
        max_length=20,
        choices=Difficulty.choices,
        default=Difficulty.MEDIUM,
        help_text="Bot skill and decision profile"
    )
    bot_join_delay_seconds = models.PositiveIntegerField(
        default=5,
        help_text="Delay in seconds before a bot joins an empty table seat"
    )
    bot_min_balance_coins = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('1000.00'),
        help_text="Virtual coin balance allocated to bots"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Room Bot Configuration'
        verbose_name_plural = 'Room Bot Configurations'

    def __str__(self):
        return f"Bot Config for {self.room.name}: {self.bot_count} bots ({self.bot_difficulty})"

    def clean(self):
        super().clean()
        if self.bot_count < 0:
            raise ValidationError({'bot_count': "Bot count cannot be negative."})
        if self.room_id and hasattr(self, 'room') and self.room:
            if self.bot_count >= self.room.max_players:
                raise ValidationError({
                    'bot_count': f"Bot count ({self.bot_count}) cannot be greater than or equal to maximum player capacity ({self.room.max_players}). At least one seat must remain for human players."
                })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class RoomPlayer(models.Model):
    """
    10. Players currently seated in GameRooms (both human players and automated bots).
    """
    class Status(models.TextChoices):
        ACTIVE = 'ACTIVE', _('Active')
        WAITING = 'WAITING', _('Waiting')
        READY = 'READY', _('Ready')
        SPECTATING = 'SPECTATING', _('Spectating')
        LEFT = 'LEFT', _('Left')

    room = models.ForeignKey(
        GameRoom,
        on_delete=models.CASCADE,
        related_name='players',
        help_text="The room where this player is seated"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='game_room_players',
        null=True,
        blank=True,
        help_text="User instance if human player; null if automated bot"
    )
    seat_number = models.PositiveIntegerField(
        help_text="Table seat number (1 to max_players)"
    )
    is_bot = models.BooleanField(
        default=False,
        help_text="True if this seated player is an AI bot"
    )
    bot_name = models.CharField(
        max_length=50,
        blank=True,
        help_text="Display name if player is a bot"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True
    )
    coins_locked = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Coin stake locked at this table"
    )
    coins_refunded = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Coins refunded upon leaving room before game starts"
    )
    leave_reason = models.CharField(
        max_length=50,
        blank=True,
        default='',
        help_text="Audit reason for player leaving table"
    )
    joined_at = models.DateTimeField(auto_now_add=True)
    left_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['seat_number']
        verbose_name = 'Room Player'
        verbose_name_plural = 'Room Players'
        indexes = [
            models.Index(fields=['room', 'status']),
            models.Index(fields=['user', 'status']),
        ]

    def __str__(self):
        name = self.display_name
        return f"{name} (Seat {self.seat_number}) in {self.room.name} [{self.status}]"

    @property
    def display_name(self):
        if self.is_bot:
            return self.bot_name or f"Bot #{self.seat_number}"
        return self.user.username if self.user else "Guest Player"

