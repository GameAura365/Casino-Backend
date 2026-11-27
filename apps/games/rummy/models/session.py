"""
Rummy Game Session Model.
"""
import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models
from .room import RummyRoom


class RummyGameSession(models.Model):
    """Tracks a single Rummy match lifecycle from waiting to settlement."""

    class Status(models.TextChoices):
        WAITING = 'WAITING', 'Waiting for Players'
        ACTIVE = 'ACTIVE', 'Active'
        COMPLETED = 'COMPLETED', 'Completed'
        CANCELLED = 'CANCELLED', 'Cancelled'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room = models.ForeignKey(
        RummyRoom,
        on_delete=models.CASCADE,
        related_name='sessions',
        db_index=True,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.WAITING,
        db_index=True,
    )
    current_turn = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='rummy_active_turns',
    )
    winner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='rummy_wins',
    )
    pot_amount = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal('0.00'))
    commission_amount = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal('0.00'))
    winning_amount = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal('0.00'))

    # Server-only hidden state (never serialized directly to clients)
    deck_cards = models.JSONField(default=list, blank=True)
    open_pile = models.JSONField(default=list, blank=True)
    wild_joker = models.CharField(max_length=24, blank=True, default='')

    # Idempotency & Result Lock
    is_settled = models.BooleanField(default=False, db_index=True)
    result_payload = models.JSONField(default=dict, blank=True)

    turn_started_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    declared_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'rummy_game_sessions'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['room', 'status']),
            models.Index(fields=['status', 'is_settled']),
        ]

    def __str__(self):
        return f"RummyGame {self.id} [{self.status}]"

