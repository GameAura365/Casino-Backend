"""
Rummy Scoreboard Model.
Tracks cumulative scores across multiple games in a room session.
"""
import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models
from .room import RummyRoom


class RummyScoreboard(models.Model):
    """Tracks cumulative scores for a room session across multiple games."""
    
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room = models.OneToOneField(
        RummyRoom,
        on_delete=models.CASCADE,
        related_name='scoreboard',
        db_index=True,
    )
    game_count = models.PositiveIntegerField(default=0)
    max_games = models.PositiveIntegerField(default=10)
    round_limit = models.PositiveIntegerField(default=5)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'rummy_scoreboards'

    def __str__(self):
        return f"Scoreboard for {self.room.room_name} - {self.game_count}/{self.max_games} games"

    def should_reset_round(self) -> bool:
        """Check if scores should reset (after 5 rounds, 6th starts fresh)."""
        return self.game_count > 0 and self.game_count % self.round_limit == 0

    def is_complete(self) -> bool:
        """Check if max games reached."""
        return self.game_count >= self.max_games

    def next_game_number(self) -> int:
        """Get the next game number."""
        return self.game_count + 1


class RummyPlayerScore(models.Model):
    """Per-player cumulative score in a room session."""
    
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    scoreboard = models.ForeignKey(
        RummyScoreboard,
        on_delete=models.CASCADE,
        related_name='player_scores',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='rummy_session_scores',
    )
    total_score = models.PositiveIntegerField(default=0)
    games_played = models.PositiveIntegerField(default=0)
    games_won = models.PositiveIntegerField(default=0)
    games_lost = models.PositiveIntegerField(default=0)
    is_bot = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'rummy_player_scores'
        unique_together = [('scoreboard', 'user')]
        ordering = ['total_score']

    def __str__(self):
        return f"{self.user.username}: {self.total_score} pts ({self.games_played} games)"
