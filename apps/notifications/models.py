from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class Notification(models.Model):
    """
    Centralized In-App & Real-Time Notification model.
    Tracks all domain events across accounts, wallets, agents, rooms, and game sessions.
    """
    class NotificationType(models.TextChoices):
        SYSTEM = 'SYSTEM', _('System Alert')
        TRANSACTION = 'TRANSACTION', _('Coin Transaction')
        GAME = 'GAME', _('Game Event')
        PROMOTION = 'PROMOTION', _('Promotion')

    class EventType(models.TextChoices):
        REGISTRATION_SUCCESS = 'REGISTRATION_SUCCESS', _('Registration Success')
        USER_COIN_PURCHASE_REQUEST = 'USER_COIN_PURCHASE_REQUEST', _('User Coin Purchase Request')
        AGENT_PURCHASE_APPROVED = 'AGENT_PURCHASE_APPROVED', _('Agent Purchase Approved')
        AGENT_PURCHASE_REJECTED = 'AGENT_PURCHASE_REJECTED', _('Agent Purchase Rejected')
        USER_COIN_SELLING_REQUEST = 'USER_COIN_SELLING_REQUEST', _('User Coin Selling Request')
        AGENT_SELLING_APPROVED = 'AGENT_SELLING_APPROVED', _('Agent Selling Approved')
        AGENT_SELLING_REJECTED = 'AGENT_SELLING_REJECTED', _('Agent Selling Rejected')
        AGENT_COIN_PURCHASE_REQUEST = 'AGENT_COIN_PURCHASE_REQUEST', _('Agent Coin Purchase Request')
        ADMIN_COIN_ALLOCATION = 'ADMIN_COIN_ALLOCATION', _('Admin Coin Allocation')
        GAME_START = 'GAME_START', _('Game Start')
        GAME_WIN = 'GAME_WIN', _('Game Win')
        GAME_LOSS = 'GAME_LOSS', _('Game Loss')
        GAME_CANCEL = 'GAME_CANCEL', _('Game Cancellation')
        PASSWORD_RESET_REQUEST = 'PASSWORD_RESET_REQUEST', _('Password Reset Request')
        SYSTEM = 'SYSTEM', _('System Alert')

    class Category(models.TextChoices):
        ACCOUNT = 'ACCOUNT', _('Account & Identity')
        WALLET = 'WALLET', _('Wallet & Coins')
        GAME = 'GAME', _('Game & Matchmaking')
        SYSTEM = 'SYSTEM', _('System & Platform')

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications',
        db_index=True,
        help_text="Target recipient user"
    )
    title = models.CharField(
        max_length=150,
        help_text="Brief headline summary"
    )
    message = models.TextField(
        help_text="Full notification text content"
    )
    notification_type = models.CharField(
        max_length=30,
        choices=NotificationType.choices,
        default=NotificationType.SYSTEM,
        help_text="Legacy category group"
    )
    event_type = models.CharField(
        max_length=40,
        choices=EventType.choices,
        default=EventType.SYSTEM,
        db_index=True,
        help_text="Specific domain lifecycle trigger"
    )
    category = models.CharField(
        max_length=20,
        choices=Category.choices,
        default=Category.SYSTEM,
        db_index=True,
        help_text="Top-level functional domain"
    )
    data = models.JSONField(
        default=dict,
        blank=True,
        help_text="Arbitrary contextual metadata (e.g. coin amounts, match codes, request IDs)"
    )
    is_read = models.BooleanField(
        default=False,
        db_index=True,
        help_text="Whether this notification has been viewed by user"
    )
    read_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp when user marked notification as read"
    )
    created_at = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        help_text="Timestamp when notification was created"
    )

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'is_read', '-created_at']),
            models.Index(fields=['user', 'event_type']),
        ]

    def __str__(self):
        return f"[{self.event_type}] {self.user.username}: {self.title}"

    @property
    def agent(self):
        """Alias for recipient when notification target is an agent."""
        return self.user

    @property
    def reference_id(self):
        """Helper to extract reference/request ID from metadata payload."""
        if isinstance(self.data, dict):
            return self.data.get('reference_id') or self.data.get('request_id')
        return None

    @reference_id.setter
    def reference_id(self, value):
        """Setter to allow assigning reference_id directly into the data JSON field."""
        if not isinstance(self.data, dict):
            self.data = {}
        self.data['reference_id'] = str(value)

    def mark_as_read(self):
        """Marks notification as read."""
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=['is_read', 'read_at'])

    def to_dict(self):
        """Serializes notification to standard dict for WebSocket & API delivery."""
        return {
            "id": self.id,
            "user_id": self.user_id,
            "title": self.title,
            "message": self.message,
            "notification_type": self.notification_type,
            "event_type": self.event_type,
            "category": self.category,
            "data": self.data,
            "is_read": self.is_read,
            "read_at": self.read_at.isoformat() if self.read_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
