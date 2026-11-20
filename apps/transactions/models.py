import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models


class Transaction(models.Model):
    class TxType(models.TextChoices):
        DEPOSIT = 'DEPOSIT', 'Coin Deposit'
        WITHDRAWAL = 'WITHDRAWAL', 'Coin Withdrawal'
        GAME_BET = 'GAME_BET', 'Game Entry Fee'
        GAME_WIN = 'GAME_WIN', 'Game Win Prize'
        AGENT_TRANSFER = 'AGENT_TRANSFER', 'Agent Coin Transfer'
        BONUS = 'BONUS', 'Promotional Bonus'
        REFUND = 'REFUND', 'Game Cancellation Refund'

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        SUCCESS = 'SUCCESS', 'Success'
        FAILED = 'FAILED', 'Failed'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='transactions'
    )
    tx_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    tx_type = models.CharField(max_length=20, choices=TxType.choices)
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    description = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.tx_type} - {self.amount} Coins ({self.user.username})"
