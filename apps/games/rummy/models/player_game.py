"""
Rummy Player Game Participation Model.
"""
import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models
from .session import RummyGameSession


class RummyPlayerGame(models.Model):
    """Per-player state inside a RummyGameSession."""

    class Status(models.TextChoices):
        WAITING = 'WAITING', 'Waiting'
        PLAYING = 'PLAYING', 'Playing'
        DROPPED = 'DROPPED', 'Dropped'
        AUTO_DROPPED = 'AUTO_DROPPED', 'Auto Dropped'
        DECLARED = 'DECLARED', 'Declared'
        LOST = 'LOST', 'Lost'
        WON = 'WON', 'Won'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='rummy_player_games',
        db_index=True,
    )
    game = models.ForeignKey(
        RummyGameSession,
        on_delete=models.CASCADE,
        related_name='players',
        db_index=True,
    )
    seat_index = models.PositiveSmallIntegerField(default=0)
    bet_amount = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal('0.00'))
    cards = models.JSONField(default=list, blank=True)
    score = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.WAITING,
        db_index=True,
    )
    has_drawn = models.BooleanField(default=False)
    turns_taken = models.PositiveIntegerField(default=0)
    missed_turns = models.PositiveSmallIntegerField(default=0)
    is_winner = models.BooleanField(default=False)
    joined_at = models.DateTimeField(auto_now_add=True)
    dropped_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'rummy_player_games'
        ordering = ['seat_index', 'joined_at']
        unique_together = [('user', 'game')]
        indexes = [
            models.Index(fields=['game', 'status']),
            models.Index(fields=['user', 'status']),
        ]

    def __str__(self):
        return f"{self.user.username} in {self.game_id} [{self.status}]"

