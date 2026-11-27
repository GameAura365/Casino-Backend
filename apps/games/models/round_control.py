"""
Models for Unified 10-Round Bot/User Win Pattern and 15-Second Admin Result Override.
"""
from django.conf import settings
from django.db import models


class GamePatternCounter(models.Model):
    """Tracks the per-game round counter for the 10-round Bot/User win cycle."""
    game_type = models.CharField(max_length=32, unique=True, db_index=True)
    round_counter = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'game_pattern_counters'

    def __str__(self):
        return f"{self.game_type}: round {self.round_counter}"


class AdminRoundOverride(models.Model):
    """
    Tracks a live game round during its 15-second Admin Result Override window.
    If Admin declares `admin_result` before settlement, that result is used;
    otherwise settlement falls back to the 10-round Bot/User win pattern.
    """
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending Admin/Auto'
        DECLARED = 'DECLARED', 'Declared by Admin'
        SETTLED = 'SETTLED', 'Settled'

    game_type = models.CharField(max_length=32, db_index=True)
    round_id = models.CharField(max_length=64, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='admin_round_overrides',
    )
    user_selection = models.CharField(max_length=32, blank=True, default='')
    bet_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    admin_result = models.CharField(max_length=32, blank=True, default='')
    resolved_result = models.CharField(max_length=32, blank=True, default='')
    outcome_source = models.CharField(max_length=24, default='PENDING')
    declared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )
    window_expires_at = models.DateTimeField()
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'admin_round_overrides'
        unique_together = [('game_type', 'round_id')]
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'window_expires_at']),
        ]

    def __str__(self):
        return f"{self.game_type} #{self.round_id} [{self.status}]"

