"""
Database Models for Satta Matka:
- MatkaMarket: Bazaars, timings, live status, and current declared result display
- MatkaRate: Configurable game type payout ratios and min/max bet bounds
- MatkaResult: Historical declared Open/Close Pana, Ank, and Jodi results
- MatkaBet: User bets with atomic wallet deduction and settlement status
- MatkaSettlement: Settlement batch summary per result declaration
- MatkaHoliday: Market holiday schedule
"""
from decimal import Decimal
from django.conf import settings
from django.db import models
from core.models.base import BaseModel


class MatkaMarket(BaseModel):
    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        CLOSED = 'closed', 'Closed'
        SUSPENDED = 'suspended', 'Suspended'

    class LiveStatus(models.TextChoices):
        LIVE_OPEN = 'live_open', 'Live Open'
        RESULT_AWAITED = 'result_awaited', 'Result Awaited'
        CLOSED = 'closed', 'Closed'
        SUSPENDED = 'suspended', 'Suspended'

    market_id = models.CharField(max_length=64, unique=True, db_index=True)
    name = models.CharField(max_length=120)
    open_time = models.CharField(max_length=10, default='14:00')
    close_time = models.CharField(max_length=10, default='19:00')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    live_status = models.CharField(max_length=24, choices=LiveStatus.choices, default=LiveStatus.LIVE_OPEN, db_index=True)
    cutoff_minutes = models.PositiveIntegerField(default=10)
    min_bet = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('10.00'))
    max_bet = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('50000.00'))
    deluxe_rates = models.JSONField(default=dict, blank=True)
    current_result = models.CharField(max_length=32, default='*** - ** - ***')
    last_open_pana = models.CharField(max_length=10, blank=True, default='')
    last_open_ank = models.CharField(max_length=4, blank=True, default='')
    last_close_pana = models.CharField(max_length=10, blank=True, default='')
    last_close_ank = models.CharField(max_length=4, blank=True, default='')
    last_jodi = models.CharField(max_length=4, blank=True, default='')
    last_result_date = models.CharField(max_length=20, blank=True, default='')
    days_active = models.JSONField(default=list)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'matka_markets'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} ({self.live_status}) [{self.current_result}]"


class MatkaRate(BaseModel):
    game_type_id = models.CharField(max_length=40, unique=True, db_index=True)
    game_type_name = models.CharField(max_length=80)
    tagline = models.CharField(max_length=200, blank=True, default='')
    description = models.TextField(blank=True, default='')
    payout_multiplier = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('9.50'))
    payout_ratio = models.CharField(max_length=32, default='1:9.5')
    min_bet = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('10.00'))
    max_bet = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('25000.00'))
    enabled = models.BooleanField(default=True)
    requires_session = models.BooleanField(default=True)
    badge = models.CharField(max_length=40, blank=True, default='')

    class Meta:
        db_table = 'matka_rates'
        ordering = ['id']

    def __str__(self):
        return f"{self.game_type_name} ({self.payout_ratio})"


class MatkaResult(BaseModel):
    class Stage(models.TextChoices):
        OPEN_ONLY = 'open_only', 'Open Only'
        CLOSE_ONLY = 'close_only', 'Close Only'
        FULL = 'full', 'Full'

    result_id = models.CharField(max_length=64, unique=True, db_index=True)
    market = models.ForeignKey(MatkaMarket, on_delete=models.CASCADE, related_name='results')
    result_date = models.CharField(max_length=20, db_index=True)
    open_pana = models.CharField(max_length=10, blank=True, default='')
    open_ank = models.CharField(max_length=4, blank=True, default='')
    close_pana = models.CharField(max_length=10, blank=True, default='')
    close_ank = models.CharField(max_length=4, blank=True, default='')
    jodi = models.CharField(max_length=4, blank=True, default='')
    stage = models.CharField(max_length=20, choices=Stage.choices, default=Stage.FULL)
    declared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='declared_matka_results'
    )
    declared_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'matka_results'
        ordering = ['-declared_at']
        constraints = [
            models.UniqueConstraint(
                fields=['market', 'result_date'],
                name='uniq_matka_result_market_date',
            ),
        ]

    def __str__(self):
        return f"{self.market.name} {self.result_date}: {self.open_pana}-{self.jodi}-{self.close_pana}"


class MatkaBet(BaseModel):
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        WON = 'WON', 'Won'
        LOST = 'LOST', 'Lost'
        CANCELLED = 'CANCELLED', 'Cancelled'

    class Session(models.TextChoices):
        OPEN = 'OPEN', 'Open'
        CLOSE = 'CLOSE', 'Close'
        FULL = 'FULL', 'Full'

    bet_id = models.CharField(max_length=64, unique=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='matka_bets')
    market = models.ForeignKey(MatkaMarket, on_delete=models.CASCADE, related_name='bets')
    settlement = models.ForeignKey(
        'MatkaSettlement',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='settled_bets',
        help_text="Settlement that evaluated this bet (used for auditable void/rollback).",
    )
    game_type = models.CharField(max_length=40, db_index=True)
    game_type_name = models.CharField(max_length=80)
    session = models.CharField(max_length=10, choices=Session.choices, default=Session.OPEN)
    numbers = models.JSONField(default=list)
    amount_per_number = models.DecimalField(max_digits=12, decimal_places=2)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2)
    payout_multiplier = models.DecimalField(max_digits=12, decimal_places=2)
    potential_win = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    won_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    winning_numbers = models.JSONField(default=list)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    idempotency_key = models.CharField(max_length=80, null=True, blank=True, db_index=True)
    settled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'matka_bets'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['market', 'status'], name='matka_bet_market_status_idx'),
            models.Index(fields=['user', 'status'], name='matka_bet_user_status_idx'),
            models.Index(fields=['market', 'created_at'], name='matka_bet_market_created_idx'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'idempotency_key'],
                name='uniq_matka_bet_user_idem',
            ),
        ]

    def __str__(self):
        return f"{self.bet_id} {self.user.username} {self.market.name} {self.game_type} ({self.total_amount})"


class MatkaSettlement(BaseModel):
    class Status(models.TextChoices):
        COMPLETED = 'completed', 'Completed'
        PENDING = 'pending', 'Pending'
        ROLLED_BACK = 'rolled_back', 'Rolled Back'

    settlement_id = models.CharField(max_length=64, unique=True, db_index=True)
    market = models.ForeignKey(MatkaMarket, on_delete=models.CASCADE, related_name='settlements')
    result = models.ForeignKey(MatkaResult, null=True, blank=True, on_delete=models.SET_NULL, related_name='settlements')
    declared_result = models.CharField(max_length=40)
    total_bets_evaluated = models.PositiveIntegerField(default=0)
    won_bets_count = models.PositiveIntegerField(default=0)
    total_credited = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.COMPLETED)
    settled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    settled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'matka_settlements'
        ordering = ['-settled_at']

    def __str__(self):
        return f"{self.settlement_id} - {self.market.name}: {self.declared_result}"


class MatkaHoliday(BaseModel):
    holiday_id = models.CharField(max_length=40, unique=True, db_index=True)
    date = models.CharField(max_length=20)
    market_name = models.CharField(max_length=120)
    reason = models.CharField(max_length=255)
    holiday_type = models.CharField(max_length=40, default='Full Day Close')

    class Meta:
        db_table = 'matka_holidays'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.date} - {self.market_name}: {self.reason}"

