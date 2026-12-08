"""
Database models for Wallet Management and Auditable Ledger.
"""
import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models


class Wallet(models.Model):
    """
    Individual coin wallet belonging to a user, agent, or administrator.
    Maintains available and locked coins with database check constraints
    guaranteeing non-negative balances.
    """
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='wallet',
        verbose_name="Wallet Owner"
    )
    available_coins = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        verbose_name="Available Coins",
        help_text="Coins available for gameplay, withdrawals, or transfers"
    )
    locked_coins = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        verbose_name="Locked Coins",
        help_text="Coins temporarily locked/reserved in game matches or pending withdrawals"
    )
    is_locked = models.BooleanField(
        default=False,
        verbose_name="Wallet Frozen",
        help_text="Safety freeze: prevents any coin debit/lock while under security investigation"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created At")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Updated At")

    class Meta:
        verbose_name = 'Wallet'
        verbose_name_plural = 'Wallets'
        constraints = [
            models.CheckConstraint(
                check=models.Q(available_coins__gte=0),
                name='check_wallet_positive_available'
            ),
            models.CheckConstraint(
                check=models.Q(locked_coins__gte=0),
                name='check_wallet_positive_locked'
            ),
        ]

    @property
    def total_balance(self) -> Decimal:
        """Total coins owned by user (available + locked)."""
        return self.available_coins + self.locked_coins

    @property
    def total_coins(self) -> Decimal:
        return self.total_balance

    def __str__(self):
        return f"{self.user.username}'s Wallet (Available: {self.available_coins}, Locked: {self.locked_coins})"


class WalletTransaction(models.Model):
    """
    Auditable double-entry ledger.
    Every balance modification MUST produce a corresponding immutable ledger entry.
    """
    class TransactionType(models.TextChoices):
        CREDIT = 'CREDIT', 'Credit (Coin Increase)'
        DEBIT = 'DEBIT', 'Debit (Coin Decrease)'
        LOCK = 'LOCK', 'Lock (Reserve Coins)'
        UNLOCK = 'UNLOCK', 'Unlock (Release Coins)'

    class Category(models.TextChoices):
        DEPOSIT = 'DEPOSIT', 'Coin Deposit'
        WITHDRAWAL = 'WITHDRAWAL', 'Withdrawal Payout'
        GAME_BET = 'GAME_BET', 'Game Entry Stake'
        GAME_WIN = 'GAME_WIN', 'Game Win Prize'
        BONUS = 'BONUS', 'Starter / Promotional Bonus'
        REFUND = 'REFUND', 'Cancelled Game Refund'
        AGENT_TRANSFER = 'AGENT_TRANSFER', 'Agent Coin Transfer'
        ADMIN_ADJUSTMENT = 'ADMIN_ADJUSTMENT', 'Admin Manual Adjustment'

    wallet = models.ForeignKey(
        Wallet,
        on_delete=models.CASCADE,
        related_name='ledger_entries',
        verbose_name="Target Wallet"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='wallet_transactions',
        verbose_name="Account"
    )
    tx_id = models.UUIDField(
        default=uuid.uuid4,
        editable=False,
        unique=True,
        db_index=True,
        verbose_name="Transaction UUID"
    )
    transaction_type = models.CharField(
        max_length=10,
        choices=TransactionType.choices,
        verbose_name="Transaction Type"
    )
    category = models.CharField(
        max_length=25,
        choices=Category.choices,
        default=Category.ADMIN_ADJUSTMENT,
        verbose_name="Ledger Category"
    )
    amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        verbose_name="Coin Amount",
        help_text="Positive decimal value of coins transacted"
    )

    # Balance Snapshots for complete auditability
    available_balance_before = models.DecimalField(max_digits=15, decimal_places=2)
    available_balance_after = models.DecimalField(max_digits=15, decimal_places=2)
    locked_balance_before = models.DecimalField(max_digits=15, decimal_places=2)
    locked_balance_after = models.DecimalField(max_digits=15, decimal_places=2)

    reference_id = models.CharField(
        max_length=100,
        blank=True,
        db_index=True,
        verbose_name="Reference ID",
        help_text="Optional external identifier (e.g. game session ID, payment ID)"
    )
    description = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Description / Audit Note"
    )
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='authorized_wallet_transactions',
        verbose_name="Authorized By"
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="Timestamp")

    class Meta:
        verbose_name = 'Wallet Transaction'
        verbose_name_plural = 'Wallet Transactions'
        ordering = ['-created_at']
        indexes = [
            models.Index(
                fields=['user', 'reference_id', 'category'],
                name='wallet_tx_user_ref_cat_idx',
            ),
        ]

    def __str__(self):
        return f"[{self.transaction_type}] {self.amount} Coins - {self.user.username} ({self.category})"


class CoinPurchaseRequest(models.Model):
    """
    User Coin Purchase Request entity.
    A player submits a coin purchase request to their assigned agent.
    The agent manually verifies the payment, then approves (deducting coins from
    agent wallet and crediting player wallet) or rejects the request.
    """
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending Agent Verification'
        APPROVED = 'APPROVED', 'Approved & Coins Credited'
        REJECTED = 'REJECTED', 'Rejected'
        CANCELLED = 'CANCELLED', 'Cancelled by Player'

    request_id = models.CharField(
        max_length=32,
        unique=True,
        db_index=True,
        editable=False,
        verbose_name="Request ID"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='coin_purchase_requests',
        limit_choices_to={'role': 'USER'},
        verbose_name="Requesting Player"
    )
    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='assigned_coin_purchase_requests',
        limit_choices_to={'role': 'AGENT'},
        verbose_name="Assigned Agent"
    )
    amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        verbose_name="Coins Requested",
        help_text="Amount of coins the player wants to purchase"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
        verbose_name="Request Status"
    )

    # Payment Verification Details
    payment_mode = models.CharField(
        max_length=50,
        default="UPI",
        verbose_name="Payment Mode",
        help_text="e.g. UPI, BANK_TRANSFER, CASH, GPAY, PHONEPE"
    )
    payment_reference = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="Payment Reference / UTR Number",
        help_text="Transaction reference / UTR number provided by player for verification"
    )
    payment_proof = models.ImageField(
        upload_to='payment_receipts/',
        null=True,
        blank=True,
        verbose_name="Payment Proof / Screenshot"
    )
    user_notes = models.TextField(
        blank=True,
        verbose_name="Player Notes",
        help_text="Optional remarks from the player"
    )

    # Agent Audit & Verification Details
    agent_remarks = models.TextField(
        blank=True,
        verbose_name="Agent Remarks / Verification Reason",
        help_text="Notes entered by agent during approval or rejection"
    )
    verified_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Verified / Processed At"
    )

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Coin Purchase Request'
        verbose_name_plural = 'Coin Purchase Requests'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                check=models.Q(amount__gt=0),
                name='check_coin_purchase_positive_amount'
            )
        ]

    def save(self, *args, **kwargs):
        if not self.request_id:
            import uuid
            self.request_id = f"UPR-{uuid.uuid4().hex[:10].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.request_id} - {self.user.username} -> {self.agent.username} ({self.amount} Coins) [{self.status}]"


class CoinSellingRequest(models.Model):
    """
    User Coin Selling Request entity.
    A player submits a coin selling (cash-out) request to their assigned agent.
    Backend immediately reserves (locks) the requested coins in the player's wallet.
    The agent reviews the request:
    - On approval: reserved coins are transferred from player's locked balance to agent's wallet.
      Agent records external payment reference (e.g. UTR / IMPS ref) and payment confirmation.
    - On rejection: reserved coins are unlocked back to the player's available balance.
    """
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending Agent Review'
        APPROVED = 'APPROVED', 'Approved (Coins Transferred)'
        PAYMENT_PENDING = 'PAYMENT_PENDING', 'Payment Pending'
        PAYMENT_COMPLETED = 'PAYMENT_COMPLETED', 'Payment Completed'
        REJECTED = 'REJECTED', 'Rejected'
        CANCELLED = 'CANCELLED', 'Cancelled by Player'

    class PayoutMode(models.TextChoices):
        UPI = 'UPI', 'UPI / QR'
        BANK_TRANSFER = 'BANK_TRANSFER', 'Bank Transfer / IMPS / NEFT'
        CASH = 'CASH', 'Cash'
        CRYPTO = 'CRYPTO', 'Cryptocurrency'
        OTHER = 'OTHER', 'Other'

    request_id = models.CharField(
        max_length=32,
        unique=True,
        db_index=True,
        editable=False,
        verbose_name="Request ID"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='coin_selling_requests',
        limit_choices_to={'role': 'USER'},
        verbose_name="Selling Player"
    )
    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='assigned_coin_selling_requests',
        limit_choices_to={'role': 'AGENT'},
        verbose_name="Assigned Agent"
    )
    amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        verbose_name="Coins to Sell",
        help_text="Amount of coins the player wishes to redeem / sell"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
        verbose_name="Request Status"
    )

    # Player Payout Details (Destination for external fiat payment)
    payout_mode = models.CharField(
        max_length=50,
        choices=PayoutMode.choices,
        default=PayoutMode.UPI,
        verbose_name="Payout Mode"
    )
    account_holder_name = models.CharField(
        max_length=120,
        blank=True,
        null=True,
        verbose_name="Account Holder / Beneficiary Name"
    )
    account_number = models.CharField(
        max_length=64,
        blank=True,
        null=True,
        verbose_name="Account Number / Phone"
    )
    ifsc_code = models.CharField(
        max_length=32,
        blank=True,
        null=True,
        verbose_name="Bank IFSC Code"
    )
    bank_name = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        verbose_name="Bank Name"
    )
    upi_id = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        verbose_name="Player UPI ID"
    )
    user_notes = models.TextField(
        blank=True,
        null=True,
        verbose_name="Player Notes"
    )

    # Agent Payment & Audit Details
    payment_mode = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        verbose_name="Payment Mode Used by Agent"
    )
    payment_reference = models.CharField(
        max_length=128,
        blank=True,
        null=True,
        db_index=True,
        verbose_name="Payment UTR / Transaction Reference"
    )
    payment_proof = models.ImageField(
        upload_to='selling_payment_receipts/%Y/%m/%d/',
        null=True,
        blank=True,
        verbose_name="Agent Payment Receipt / Proof"
    )
    agent_remarks = models.TextField(
        blank=True,
        null=True,
        verbose_name="Agent Remarks / Audit Trail"
    )

    # Lifecycle Timestamps
    approved_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Approved At"
    )
    payment_confirmed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Payment Confirmed At"
    )
    rejected_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Rejected At"
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'coin_selling_requests'
        verbose_name = 'Coin Selling Request'
        verbose_name_plural = 'Coin Selling Requests'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                check=models.Q(amount__gt=0),
                name='check_coin_selling_positive_amount'
            )
        ]

    def save(self, *args, **kwargs):
        if not self.request_id:
            import uuid
            self.request_id = f"USR-{uuid.uuid4().hex[:10].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.request_id} - {self.user.username} -> {self.agent.username} ({self.amount} Coins) [{self.status}]"

