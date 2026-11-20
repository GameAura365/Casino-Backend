import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models


class TopUpOrder(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        SUCCESS = 'SUCCESS', 'Success'
        FAILED = 'FAILED', 'Failed'

    order_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='top_ups'
    )
    fiat_amount = models.DecimalField(max_digits=12, decimal_places=2)
    coins_awarded = models.DecimalField(max_digits=12, decimal_places=2)
    payment_gateway = models.CharField(max_length=50, default='MANUAL')
    gateway_reference = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"TopUp {self.order_id} - {self.user.username} ({self.status})"


class WithdrawalRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'
        PROCESSED = 'PROCESSED', 'Processed'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='withdrawals'
    )
    coins_amount = models.DecimalField(max_digits=12, decimal_places=2)
    fiat_amount = models.DecimalField(max_digits=12, decimal_places=2)
    bank_account_info = models.JSONField(help_text="Account details, UPI ID, or Wallet ID")
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PENDING)
    admin_remark = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Withdrawal {self.id} - {self.user.username} ({self.status})"
