"""Database models for live sports events and non-secret streaming session audit."""
from django.conf import settings
from django.db import models


class SportsEvent(models.Model):
    class SportType(models.TextChoices):
        CRICKET = 'cricket', 'Cricket'
        FOOTBALL = 'football', 'Football'
        TENNIS = 'tennis', 'Tennis'
        HORSE_RACING = 'horse-racing', 'Horse Racing'
        GREYHOUND = 'greyhound', 'Greyhound'

    class EventStatus(models.TextChoices):
        LIVE = 'live', 'Live'
        UPCOMING = 'upcoming', 'Upcoming'
        FINISHED = 'finished', 'Finished'
        CANCELLED = 'cancelled', 'Cancelled'

    external_event_id = models.CharField(max_length=128, unique=True, db_index=True)
    sport = models.CharField(max_length=24, choices=SportType.choices, db_index=True)
    tournament = models.CharField(max_length=200, blank=True, default='')
    home_team = models.CharField(max_length=150)
    away_team = models.CharField(max_length=150)
    start_time = models.DateTimeField(null=True, blank=True, db_index=True)
    status = models.CharField(
        max_length=20,
        choices=EventStatus.choices,
        default=EventStatus.UPCOMING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['status', 'start_time']
        indexes = [
            models.Index(fields=['sport', 'status']),
        ]

    @property
    def name(self) -> str:
        if self.away_team and self.away_team not in ('Team B', 'Away'):
            return f"{self.home_team} vs {self.away_team}"
        return self.home_team

    def __str__(self) -> str:
        return f"[{self.sport}] {self.external_event_id} ({self.status})"


class StreamingSession(models.Model):
    """
    Tracks authorized live streaming session metadata without storing
    sensitive stream tokens or temporary signed playback URLs permanently.
    """

    class StreamStatus(models.TextChoices):
        AVAILABLE = 'AVAILABLE', 'Available'
        UNAVAILABLE = 'UNAVAILABLE', 'Unavailable'
        UNAUTHORIZED = 'UNAUTHORIZED', 'Unauthorized'
        EXPIRED = 'EXPIRED', 'Expired'
        SETUP_REQUIRED = 'SETUP_REQUIRED', 'Setup Required'

    class StreamType(models.TextChoices):
        LIVE = 'LIVE', 'Live'
        VOD = 'VOD', 'VOD'
        UNKNOWN = 'UNKNOWN', 'Unknown'

    event = models.ForeignKey(
        SportsEvent,
        on_delete=models.CASCADE,
        related_name='streaming_sessions',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sports_streaming_sessions',
    )
    stream_status = models.CharField(
        max_length=24,
        choices=StreamStatus.choices,
        default=StreamStatus.UNAVAILABLE,
        db_index=True,
    )
    stream_type = models.CharField(
        max_length=16,
        choices=StreamType.choices,
        default=StreamType.UNKNOWN,
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['event', 'stream_status', '-created_at']),
        ]

    def __str__(self) -> str:
        return f"{self.event.external_event_id} -> {self.stream_status} ({self.stream_type})"


class SportsBet(models.Model):
    """
    Player sports bet placed on internal / licensed sportsbook markets
    (Match Odds, Bookmaker, and Cricket Fancy / Session lines).
    Debits risk_amount atomically from available_coins on placement and
    credits payout_amount on WIN or VOID settlement via WalletService.
    """

    class MarketType(models.TextChoices):
        MATCH_ODDS = 'MATCH_ODDS', 'Match Odds'
        BOOKMAKER = 'BOOKMAKER', 'Bookmaker'
        FANCY = 'FANCY', 'Fancy / Session'

    class BetSide(models.TextChoices):
        BACK = 'BACK', 'Back / Yes'
        LAY = 'LAY', 'Lay / No'

    class BetStatus(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        WON = 'WON', 'Won'
        LOST = 'LOST', 'Lost'
        VOID = 'VOID', 'Void / Refunded'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='sports_bets',
    )
    sport = models.CharField(max_length=24, choices=SportsEvent.SportType.choices, db_index=True)
    event_id = models.CharField(max_length=128, db_index=True)
    event_name = models.CharField(max_length=255)
    competition_name = models.CharField(max_length=200, blank=True, default='')
    market_id = models.CharField(max_length=128, db_index=True)
    market_name = models.CharField(max_length=180)
    market_type = models.CharField(
        max_length=20,
        choices=MarketType.choices,
        default=MarketType.MATCH_ODDS,
        db_index=True,
    )
    selection_id = models.CharField(max_length=128, db_index=True)
    runner_name = models.CharField(max_length=200)
    bet_side = models.CharField(max_length=8, choices=BetSide.choices, default=BetSide.BACK)
    odds = models.DecimalField(max_digits=10, decimal_places=2)
    line_value = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    stake = models.DecimalField(max_digits=15, decimal_places=2)
    risk_amount = models.DecimalField(max_digits=15, decimal_places=2)
    potential_profit = models.DecimalField(max_digits=15, decimal_places=2)
    payout_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    status = models.CharField(
        max_length=16,
        choices=BetStatus.choices,
        default=BetStatus.PENDING,
        db_index=True,
    )
    winner_selection_id = models.CharField(max_length=128, blank=True, default='')
    result_summary = models.CharField(max_length=255, blank=True, default='')
    placed_at = models.DateTimeField(auto_now_add=True, db_index=True)
    settled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-placed_at']
        indexes = [
            models.Index(fields=['user', 'status', '-placed_at']),
            models.Index(fields=['market_id', 'status']),
            models.Index(fields=['event_id', 'status']),
        ]

    def __str__(self) -> str:
        return f"Bet#{self.id} {self.user.username} {self.bet_side} {self.runner_name} @ {self.odds} ({self.status})"


class SportsMatchVisibility(models.Model):
    """
    Stores admin visibility overrides for sports exchange matches.
    All external matches default to enabled (`is_enabled=True`) unless explicitly disabled here.
    """

    external_event_id = models.CharField(max_length=128, unique=True, db_index=True)
    sport = models.CharField(
        max_length=24,
        choices=SportsEvent.SportType.choices,
        db_index=True,
    )
    match_name = models.CharField(max_length=255, blank=True, default='')
    is_enabled = models.BooleanField(default=True, db_index=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_sports_visibility',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        indexes = [
            models.Index(fields=['sport', 'is_enabled']),
        ]

    def __str__(self) -> str:
        state = 'ENABLED' if self.is_enabled else 'DISABLED'
        return f"[{self.sport}] {self.external_event_id} ({state})"

