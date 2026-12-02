from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone


class AgentProfile(models.Model):
    """
    Agent Profile entity.
    Stores agent hierarchy, commission percentages, total earnings,
    admin creator reference, and agent activity status.
    """
    class Status(models.TextChoices):
        ACTIVE = 'ACTIVE', 'Active'
        INACTIVE = 'INACTIVE', 'Inactive'
        SUSPENDED = 'SUSPENDED', 'Suspended'

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='agent_profile',
        verbose_name="User Account"
    )
    agent_code = models.CharField(
        max_length=20,
        unique=True,
        verbose_name="Agent Referral Code",
        help_text="Unique code shared with players for downline onboarding"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='created_agents',
        verbose_name="Created By Admin",
        help_text="Platform Administrator who provisioned this agent"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
        verbose_name="Agent Operational Status"
    )
    parent_agent = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='sub_agents',
        verbose_name="Parent Master Agent",
        help_text="Upline master agent for multi-tier affiliate hierarchy"
    )
    commission_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('5.00'),
        verbose_name="Commission Percentage",
        help_text="Percentage commission earned on user game volume or deposits"
    )
    total_commission_earned = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        verbose_name="Total Commission Earned"
    )
    suspended_coins = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal('0.00'),
        verbose_name="Suspended Coins",
        help_text="Coins preserved while agent is deactivated by admin; restored upon reactivation"
    )
    is_active = models.BooleanField(
        default=True,
        verbose_name="Agent Active Status",
        help_text="Controls whether the agent can log in and register downline players"
    )
    can_manage_user_status = models.BooleanField(
        default=True,
        verbose_name="Admin Policy: Can Manage User Status",
        help_text="Admin policy granting or restricting agent permission to activate/deactivate users"
    )
    max_users_limit = models.PositiveIntegerField(
        default=1000,
        verbose_name="Max Downline Users Limit",
        help_text="Maximum number of users this agent is permitted to onboard"
    )
    notes = models.TextField(
        blank=True,
        verbose_name="Admin Notes",
        help_text="Internal notes regarding this agent account"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Agent Profile'
        verbose_name_plural = 'Agent Profiles'
        ordering = ['-created_at']

    @property
    def downline_users_count(self) -> int:
        """Count of active players registered under this agent."""
        return self.user.registered_users.count()

    @property
    def sub_agents_count(self) -> int:
        """Count of sub-agents reporting to this agent."""
        return self.sub_agents.count()

    def __str__(self):
        return f"Agent {self.agent_code} - {self.user.username} ({self.commission_percentage}%)"


class AgentCoinRequest(models.Model):
    """
    Agent Coin Purchase Request entity.
    Tracks purchase requests submitted by agents, approval workflow,
    auditing remarks, and coin credit references.
    """
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending Admin Review'
        APPROVED = 'APPROVED', 'Approved & Coins Credited'
        REJECTED = 'REJECTED', 'Rejected'

    request_id = models.CharField(
        max_length=32,
        unique=True,
        db_index=True,
        editable=False,
        verbose_name="Request Reference ID"
    )
    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='coin_requests',
        limit_choices_to={'role': 'AGENT'},
        verbose_name="Requesting Agent"
    )
    amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        verbose_name="Coins Requested",
        help_text="Number of coins the agent wishes to purchase"
    )
    payment_reference = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="Payment Reference / Receipt No",
        help_text="External wire, bank transfer, or payment gateway reference ID"
    )
    payment_mode = models.CharField(
        max_length=50,
        blank=True,
        default="BANK_TRANSFER",
        verbose_name="Payment Mode"
    )
    agent_notes = models.TextField(
        blank=True,
        verbose_name="Agent Notes",
        help_text="Additional information or deposit details provided by the agent"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
        verbose_name="Request Status"
    )

    # Admin approval/rejection audit trail
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='processed_agent_coin_requests',
        verbose_name="Processed By (Admin)"
    )
    processed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Processed Timestamp"
    )
    admin_remarks = models.TextField(
        blank=True,
        verbose_name="Admin Remarks / Reason",
        help_text="Reason for approval or rejection by admin"
    )

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Agent Coin Request'
        verbose_name_plural = 'Agent Coin Requests'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                check=models.Q(amount__gt=0),
                name='check_agent_coin_request_positive_amount'
            )
        ]

    def save(self, *args, **kwargs):
        if not self.request_id:
            import uuid
            self.request_id = f"ACR-{uuid.uuid4().hex[:10].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.request_id} - {self.agent.username} ({self.amount} Coins) [{self.status}]"


class AgentPasswordResetRequest(models.Model):
    """
    Requirement 8: Agent Password Reset Request entity.
    Tracks forgot-password requests submitted by agents, admin review,
    temporary credential delivery, and audit completion history.
    """
    class RequestStatus(models.TextChoices):
        PENDING = 'PENDING', 'Pending Admin Review'
        APPROVED = 'APPROVED', 'Approved by Admin'
        REJECTED = 'REJECTED', 'Rejected by Admin'
        COMPLETED = 'COMPLETED', 'Password Reset Completed'

    Status = RequestStatus

    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='password_reset_requests',
        limit_choices_to={'role': 'AGENT'},
        verbose_name="Requesting Agent"
    )
    request_status = models.CharField(
        max_length=20,
        choices=RequestStatus.choices,
        default=RequestStatus.PENDING,
        db_index=True,
        verbose_name="Request Status"
    )
    requested_at = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        verbose_name="Requested At"
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='reviewed_agent_resets',
        verbose_name="Reviewed By Admin"
    )
    reviewed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Reviewed At"
    )
    rejection_reason = models.TextField(
        blank=True,
        default='',
        verbose_name="Rejection Reason"
    )
    reset_completed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Reset Completed At"
    )
    temp_password_hash = models.CharField(
        max_length=255,
        blank=True,
        default='',
        verbose_name="Hashed Temporary Credential",
        help_text="Secure hash of one-time temporary credential; plaintext is never stored"
    )
    reset_token = models.CharField(
        max_length=128,
        blank=True,
        default='',
        db_index=True,
        verbose_name="One-Time Reset Token"
    )
    token_expires_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Token Expiry Time"
    )
    is_used = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name="Is Token Used"
    )

    @property
    def is_token_expired(self) -> bool:
        if not self.token_expires_at:
            return False
        return timezone.now() > self.token_expires_at

    class Meta:
        verbose_name = 'Agent Password Reset Request'
        verbose_name_plural = 'Agent Password Reset Requests'
        ordering = ['-requested_at']
        indexes = [
            models.Index(fields=['agent', 'request_status']),
            models.Index(fields=['reset_token']),
        ]

    def __str__(self):
        return f"Reset #{self.id} for Agent '{self.agent.username}' [{self.request_status}]"


class AgentSession(models.Model):
    """
    Requirement 8: Agent Session and Token Tracking entity.
    Tracks active agent JWT sessions, login IP, and allows full session revocation.
    """
    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='agent_sessions',
        limit_choices_to={'role': 'AGENT'},
        verbose_name="Agent Account"
    )
    token_identifier = models.CharField(
        max_length=255,
        unique=True,
        db_index=True,
        verbose_name="Token Identifier (JTI)"
    )
    ip_address = models.GenericIPAddressField(
        null=True,
        blank=True,
        verbose_name="Login IP Address"
    )
    user_agent = models.TextField(
        blank=True,
        default='',
        verbose_name="Client User Agent"
    )
    created_at = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        verbose_name="Session Created At"
    )
    expires_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Session Expires At"
    )
    revoked_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Session Revoked At"
    )
    is_revoked = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name="Is Session Revoked"
    )

    class Meta:
        verbose_name = 'Agent Session'
        verbose_name_plural = 'Agent Sessions'
        ordering = ['-created_at']

    def revoke(self):
        if not self.is_revoked:
            self.is_revoked = True
            self.revoked_at = timezone.now()
            self.save(update_fields=['is_revoked', 'revoked_at'])

    def __str__(self):
        status_label = "REVOKED" if self.is_revoked else "ACTIVE"
        return f"Session {self.token_identifier[:10]} - Agent '{self.agent.username}' [{status_label}]"


class UserSupportRequest(models.Model):
    """
    Support request / subject submitted by an end-user to their managing Agent.
    Displayed in the Agent Panel Support desk with user name, mobile number, and subject.
    """
    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        IN_PROGRESS = 'in_progress', 'In Progress'
        RESOLVED = 'resolved', 'Resolved'
        CLOSED = 'closed', 'Closed'

    ticket_id = models.CharField(
        max_length=30,
        unique=True,
        editable=False,
        db_index=True,
        verbose_name="Ticket ID"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='user_support_requests',
        verbose_name="User"
    )
    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='agent_support_requests',
        verbose_name="Managing Agent"
    )
    user_name = models.CharField(max_length=150, verbose_name="User Name")
    mobile_number = models.CharField(max_length=20, verbose_name="Mobile Number")
    subject = models.CharField(max_length=255, verbose_name="Subject")
    description = models.TextField(blank=True, default='', verbose_name="Description")
    preferred_time = models.CharField(max_length=100, blank=True, default='', verbose_name="Preferred Time")
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.OPEN,
        db_index=True,
        verbose_name="Ticket Status"
    )
    agent_note = models.TextField(blank=True, default='', verbose_name="Agent Note")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'User Support Request'
        verbose_name_plural = 'User Support Requests'
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.ticket_id:
            import uuid
            self.ticket_id = f"SUP-{uuid.uuid4().hex[:6].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.ticket_id} - {self.user_name} ({self.mobile_number}): {self.subject}"


class AgentSupportRequest(models.Model):
    """
    Support request / subject raised by an Agent to the Platform Admin.
    Displayed in the Admin Panel Support Tickets page with agent name, phone number, and subject.
    """
    class Status(models.TextChoices):
        PENDING = 'Pending', 'Pending'
        RESOLVED = 'Resolved', 'Resolved'
        REJECTED = 'Rejected', 'Rejected'

    ticket_id = models.CharField(
        max_length=30,
        unique=True,
        editable=False,
        db_index=True,
        verbose_name="Ticket ID"
    )
    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='raised_admin_support_requests',
        verbose_name="Requesting Agent"
    )
    agent_name = models.CharField(max_length=150, verbose_name="Agent Name")
    phone_number = models.CharField(max_length=20, verbose_name="Phone Number")
    subject = models.CharField(max_length=255, verbose_name="Subject")
    description = models.TextField(blank=True, default='', verbose_name="Description")
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
        verbose_name="Ticket Status"
    )
    admin_note = models.TextField(blank=True, default='', verbose_name="Admin Note")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Agent Support Request'
        verbose_name_plural = 'Agent Support Requests'
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.ticket_id:
            import uuid
            self.ticket_id = f"AGT-{uuid.uuid4().hex[:6].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.ticket_id} - {self.agent_name} ({self.phone_number}): {self.subject}"
