"""Models for Cricket Team-Side and Ball-by-Ball coin bets."""
from django.conf import settings
from django.db import models


class CricketBet(models.Model):
    class BetCategory(models.TextChoices):
        TEAM_SIDE = 'TEAM_SIDE', 'Team Side'
        BALL_BY_BALL = 'BALL_BY_BALL', 'Ball by Ball'

    class BetSide(models.TextChoices):
        BACK = 'back', 'Back'
        LAY = 'lay', 'Lay'

    class BetStatus(models.TextChoices):
        OPEN = 'OPEN', 'Open'
        WON = 'WON', 'Won'
        LOST = 'LOST', 'Lost'
        VOID = 'VOID', 'Void'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='cricket_bets',
    )
    match_id = models.CharField(max_length=120, db_index=True)
    match_name = models.CharField(max_length=255)
    bet_category = models.CharField(
        max_length=20,
        choices=BetCategory.choices,
        default=BetCategory.TEAM_SIDE,
        db_index=True,
    )
    side = models.CharField(
        max_length=10,
        choices=BetSide.choices,
        default=BetSide.BACK,
    )
    selection = models.CharField(max_length=160)
    over_label = models.CharField(max_length=64, blank=True, default='')
    odds = models.DecimalField(max_digits=8, decimal_places=2)
    stake = models.DecimalField(max_digits=14, decimal_places=2)
    potential_payout = models.DecimalField(max_digits=14, decimal_places=2)
    status = models.CharField(
        max_length=20,
        choices=BetStatus.choices,
        default=BetStatus.OPEN,
        db_index=True,
    )
    reference_id = models.CharField(max_length=120, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f"{self.user_id}:{self.bet_category}:{self.selection} ({self.stake})"

