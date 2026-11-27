"""
Rummy Room Model.
"""
import uuid
from decimal import Decimal
from django.db import models
from apps.games.rummy.constants import DEFAULT_COMMISSION_RATE, DEFAULT_TURN_SECONDS


class RummyRoom(models.Model):
    """Represents a Rummy table/room with stake limits and player capacity."""

    class Status(models.TextChoices):
        OPEN = 'OPEN', 'Open'
        IN_GAME = 'IN_GAME', 'In Game'
        CLOSED = 'CLOSED', 'Closed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room_name = models.CharField(max_length=120, db_index=True)
    min_bet = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal('10.00'))
    max_bet = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal('5000.00'))
    min_players = models.PositiveSmallIntegerField(default=2)
    max_players = models.PositiveSmallIntegerField(default=6)
    commission_rate = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default=DEFAULT_COMMISSION_RATE,
        help_text='Platform commission fraction (e.g. 0.1000 = 10%)'
    )
    turn_seconds = models.PositiveSmallIntegerField(default=DEFAULT_TURN_SECONDS)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.OPEN,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'rummy_rooms'
        ordering = ['min_bet', 'room_name']
        indexes = [
            models.Index(fields=['status', 'min_bet']),
        ]

    def __str__(self):
        return f"{self.room_name} ({self.min_bet}-{self.max_bet}, max {self.max_players})"

