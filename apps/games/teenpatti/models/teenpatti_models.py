"""
Enterprise Teen Patti Database Models.
"""
from decimal import Decimal
from django.conf import settings
from django.db import models
from core.models.base import BaseModel
from ..constants import (
    TeenPattiRoomStatus,
    TeenPattiRoundStatus,
    TeenPattiPlayerStatus,
    TeenPattiActionType,
    RequestStatus,
    DEFAULT_BOOT_AMOUNT,
    DEFAULT_MIN_BET,
    DEFAULT_MAX_BET,
    MAX_PLAYERS_PER_ROOM,
)


class TeenPattiRoom(BaseModel):
    room_code = models.CharField(max_length=30, unique=True, db_index=True)
    name = models.CharField(max_length=100, default='Teen Patti Classic Table')
    boot_amount = models.DecimalField(max_digits=12, decimal_places=2, default=DEFAULT_BOOT_AMOUNT)
    min_bet = models.DecimalField(max_digits=12, decimal_places=2, default=DEFAULT_MIN_BET)
    max_bet = models.DecimalField(max_digits=12, decimal_places=2, default=DEFAULT_MAX_BET)
    max_players = models.PositiveSmallIntegerField(default=MAX_PLAYERS_PER_ROOM)
    status = models.CharField(
        max_length=20,
        choices=TeenPattiRoomStatus.choices,
        default=TeenPattiRoomStatus.OPEN,
        db_index=True,
    )

    class Meta:
        db_table = 'tp_game_rooms'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} ({self.room_code}) [{self.status}]"


class TeenPattiRound(BaseModel):
    round_code = models.CharField(max_length=40, unique=True, db_index=True)
    room = models.ForeignKey(TeenPattiRoom, on_delete=models.CASCADE, related_name='rounds')
    round_number = models.PositiveIntegerField(default=1)
    status = models.CharField(
        max_length=20,
        choices=TeenPattiRoundStatus.choices,
        default=TeenPattiRoundStatus.WAITING,
        db_index=True,
    )
    current_bet = models.DecimalField(max_digits=12, decimal_places=2, default=DEFAULT_MIN_BET)
    pot_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    current_turn_seat = models.PositiveSmallIntegerField(null=True, blank=True)
    winner_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='teenpatti_wins',
    )
    winning_hand_name = models.CharField(max_length=80, blank=True, default='')
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'tp_game_rounds'
        ordering = ['-created_at']

    def __str__(self):
        return f"Round {self.round_code} ({self.status}) Pot={self.pot_amount}"


class TeenPattiPlayer(BaseModel):
    room = models.ForeignKey(TeenPattiRoom, on_delete=models.CASCADE, related_name='players')
    round = models.ForeignKey(TeenPattiRound, null=True, blank=True, on_delete=models.CASCADE, related_name='players')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='teenpatti_seats')
    seat_number = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(
        max_length=20,
        choices=TeenPattiPlayerStatus.choices,
        default=TeenPattiPlayerStatus.ACTIVE,
        db_index=True,
    )
    is_seen = models.BooleanField(default=False)
    blind_rounds = models.PositiveSmallIntegerField(default=0)
    total_bet = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    locked_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'tp_players'
        ordering = ['seat_number']

    def __str__(self):
        return f"{self.user.username} Seat#{self.seat_number} ({self.status}, Seen={self.is_seen})"


class TeenPattiPlayerHand(BaseModel):
    player = models.OneToOneField(TeenPattiPlayer, on_delete=models.CASCADE, related_name='hand')
    encrypted_cards = models.TextField()
    hand_rank = models.PositiveSmallIntegerField(default=1)
    hand_strength = models.CharField(max_length=64, blank=True, default='')
    hand_label = models.CharField(max_length=80, blank=True, default='')

    class Meta:
        db_table = 'tp_player_hands'


class TeenPattiBet(BaseModel):
    round = models.ForeignKey(TeenPattiRound, on_delete=models.CASCADE, related_name='bets')
    player = models.ForeignKey(TeenPattiPlayer, on_delete=models.CASCADE, related_name='bets')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='teenpatti_bets')
    action_type = models.CharField(max_length=20, choices=TeenPattiActionType.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    pot_after = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    idempotency_key = models.CharField(max_length=100, null=True, blank=True, unique=True, db_index=True)

    class Meta:
        db_table = 'tp_game_bets'
        ordering = ['-created_at']


class TeenPattiPotTransaction(BaseModel):
    round = models.ForeignKey(TeenPattiRound, on_delete=models.CASCADE, related_name='pot_transactions')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='tp_pot_txs')
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    transaction_type = models.CharField(max_length=20)
    pot_before = models.DecimalField(max_digits=14, decimal_places=2)
    pot_after = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        db_table = 'tp_pot_transactions'
        ordering = ['-created_at']


class TeenPattiTurnHistory(BaseModel):
    round = models.ForeignKey(TeenPattiRound, on_delete=models.CASCADE, related_name='turn_history')
    player = models.ForeignKey(TeenPattiPlayer, on_delete=models.CASCADE, related_name='turns')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='tp_turns')
    action = models.CharField(max_length=20, choices=TeenPattiActionType.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    turn_order = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = 'tp_turn_history'
        ordering = ['turn_order']


class TeenPattiShowRequest(BaseModel):
    round = models.ForeignKey(TeenPattiRound, on_delete=models.CASCADE, related_name='show_requests')
    requester = models.ForeignKey(TeenPattiPlayer, on_delete=models.CASCADE, related_name='show_sent')
    target = models.ForeignKey(TeenPattiPlayer, null=True, blank=True, on_delete=models.SET_NULL, related_name='show_received')
    status = models.CharField(max_length=20, choices=RequestStatus.choices, default=RequestStatus.COMPLETED)
    winner = models.ForeignKey(TeenPattiPlayer, null=True, blank=True, on_delete=models.SET_NULL, related_name='show_won')

    class Meta:
        db_table = 'tp_show_requests'


class TeenPattiSideShowRequest(BaseModel):
    round = models.ForeignKey(TeenPattiRound, on_delete=models.CASCADE, related_name='sideshow_requests')
    requester = models.ForeignKey(TeenPattiPlayer, on_delete=models.CASCADE, related_name='sideshow_sent')
    target = models.ForeignKey(TeenPattiPlayer, on_delete=models.CASCADE, related_name='sideshow_received')
    status = models.CharField(max_length=20, choices=RequestStatus.choices, default=RequestStatus.PENDING)
    winner = models.ForeignKey(TeenPattiPlayer, null=True, blank=True, on_delete=models.SET_NULL, related_name='sideshow_won')

    class Meta:
        db_table = 'tp_sideshow_requests'
        ordering = ['-created_at']


class TeenPattiGameResult(BaseModel):
    round = models.OneToOneField(TeenPattiRound, on_delete=models.CASCADE, related_name='result')
    winner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='tp_results_won')
    winning_hand = models.CharField(max_length=80)
    pot_amount = models.DecimalField(max_digits=14, decimal_places=2)
    commission_deducted = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    net_payout = models.DecimalField(max_digits=14, decimal_places=2)
    settled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'tp_game_results'


class TeenPattiSettlementLog(BaseModel):
    round = models.ForeignKey(TeenPattiRound, on_delete=models.CASCADE, related_name='settlement_logs')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='tp_settlements')
    outcome = models.CharField(max_length=20)  # WIN / LOSS / REFUND
    locked_before = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    payout = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    commission = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    settled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'tp_settlement_logs'


class TeenPattiAuditLog(BaseModel):
    round = models.ForeignKey(TeenPattiRound, null=True, blank=True, on_delete=models.SET_NULL, related_name='audit_logs')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='tp_audit_logs')
    action = models.CharField(max_length=50, db_index=True)
    details = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        db_table = 'tp_audit_logs'
        ordering = ['-created_at']

