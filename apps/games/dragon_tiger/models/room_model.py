"""
Dragon Tiger Room Model.
"""
from decimal import Decimal
from django.db import models
from core.models.base import BaseModel
from ..constants import DragonTigerRoomStatus, DEFAULT_MIN_BET, DEFAULT_MAX_BET


class DragonTigerRoom(BaseModel):
    """
    Virtual game room / table for Dragon Tiger gameplay.
    """
    room_name = models.CharField(
        max_length=100,
        default="Standard Dragon Tiger Table",
        verbose_name="Room Name"
    )
    min_bet = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=DEFAULT_MIN_BET,
        verbose_name="Minimum Stake"
    )
    max_bet = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=DEFAULT_MAX_BET,
        verbose_name="Maximum Stake"
    )
    status = models.CharField(
        max_length=20,
        choices=DragonTigerRoomStatus.choices,
        default=DragonTigerRoomStatus.ACTIVE,
        db_index=True,
        verbose_name="Room Status"
    )
    sequence_index = models.PositiveIntegerField(
        default=0,
        verbose_name="Demo Sequence Cursor Index"
    )

    class Meta:
        db_table = 'dragon_tiger_rooms'
        verbose_name = 'Dragon Tiger Room'
        verbose_name_plural = 'Dragon Tiger Rooms'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.room_name} (#{self.id}) - {self.status}"

