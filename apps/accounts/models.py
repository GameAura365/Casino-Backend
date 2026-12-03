from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class UserManager(BaseUserManager):
    """
    Custom user manager where email and phone are unique identifiers
    and password hashing is strictly enforced.
    """

    def create_user(self, username, email, phone, name='', password=None, role=None, **extra_fields):
        if not username:
            raise ValueError('The Username field must be provided.')
        if not email:
            raise ValueError('The Email field must be provided.')
        if not phone:
            raise ValueError('The Phone number must be provided.')

        email = self.normalize_email(email)
        role = role or User.Role.USER

        user = self.model(
            username=username.strip(),
            email=email.strip().lower(),
            phone=phone.strip(),
            name=name.strip(),
            role=role,
            **extra_fields
        )

        # Secure password hashing via Django's PBKDF2/argon2
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()

        user.save(using=self._db)
        return user

    def create_superuser(self, username, email, phone, name='', password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)
        extra_fields.setdefault('is_verified', True)
        extra_fields.setdefault('role', User.Role.ADMIN)

        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')

        return self.create_user(
            username=username,
            email=email,
            phone=phone,
            name=name,
            password=password,
            **extra_fields
        )


class User(AbstractUser):
    """
    Primary User model for the gaming platform.
    Inherits from AbstractUser and adds role management, unique phone,
    custom display name, and verification tracking.
    """

    class Role(models.TextChoices):
        ADMIN = 'ADMIN', 'Admin'
        MANAGER = 'MANAGER', 'Casino Manager'
        AGENT = 'AGENT', 'Agent'
        USER = 'USER', 'User'

    # Core identity fields
    name = models.CharField(
        max_length=150,
        blank=True,
        verbose_name="Full Name",
        help_text="Full legal or display name"
    )
    email = models.EmailField(
        unique=True,
        verbose_name="Email Address",
        help_text="Unique email address used for notifications and recovery"
    )
    phone = models.CharField(
        max_length=20,
        unique=True,
        verbose_name="Phone Number",
        help_text="Unique mobile number for OTP authentication and verification"
    )
    role = models.CharField(
        max_length=10,
        choices=Role.choices,
        default=Role.USER,
        verbose_name="User Role",
        help_text="Platform access tier: ADMIN, AGENT, or USER"
    )
    is_verified = models.BooleanField(
        default=False,
        verbose_name="Account Verified",
        help_text="Designates whether the user's phone/email/KYC is verified"
    )
    is_first_login = models.BooleanField(
        default=False,
        verbose_name="First Login Flag",
        help_text="Designates whether the user is logging in for the first time"
    )
    must_change_password = models.BooleanField(
        default=False,
        verbose_name="Must Change Password",
        help_text="Requires user to change password before accessing protected endpoints"
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Created At"
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name="Updated At"
    )

    # Manager hook
    objects = UserManager()

    # Required fields for createsuperuser prompt
    REQUIRED_FIELDS = ['email', 'phone', 'name']

    class Meta:
        verbose_name = 'User'
        verbose_name_plural = 'Users'
        ordering = ['-created_at']

    # Role check helper properties
    @property
    def is_admin_role(self) -> bool:
        return self.role == self.Role.ADMIN or self.is_superuser

    @property
    def is_agent_role(self) -> bool:
        return self.role == self.Role.AGENT

    @property
    def is_user_role(self) -> bool:
        return self.role == self.Role.USER

    @property
    def is_manager_role(self) -> bool:
        return self.role == self.Role.MANAGER

    def __str__(self):
        return f"{self.username} [{self.role}] - {self.phone}"


class UserProfile(models.Model):
    """
    Dedicated profile model for standard players/users (role=USER).
    Stores gaming profile data, KYC details, and avatar.
    """
    class KYCStatus(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        SUBMITTED = 'SUBMITTED', 'Submitted'
        VERIFIED = 'VERIFIED', 'Verified'
        REJECTED = 'REJECTED', 'Rejected'

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='user_profile',
        verbose_name="User Account"
    )
    agent = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='registered_users',
        verbose_name="Managing Agent",
        help_text="Agent who registered and manages this user"
    )
    avatar = models.ImageField(
        upload_to='profiles/avatars/',
        null=True,
        blank=True,
        verbose_name="Avatar Image"
    )
    date_of_birth = models.DateField(
        null=True,
        blank=True,
        verbose_name="Date of Birth"
    )
    city = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="City"
    )
    state = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="State"
    )
    kyc_status = models.CharField(
        max_length=20,
        choices=KYCStatus.choices,
        default=KYCStatus.PENDING,
        verbose_name="KYC Verification Status"
    )
    bio = models.CharField(
        max_length=250,
        blank=True,
        verbose_name="Player Bio"
    )
    status_reason = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Status Reason",
        help_text="Reason for active or deactivated status"
    )
    status_updated_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Status Updated At"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'User Profile'
        verbose_name_plural = 'User Profiles'

    def __str__(self):
        return f"Profile of {self.user.username}"


class PasswordResetRequest(models.Model):
    """
    EndUser Password Reset Request entity.
    Tracks user-initiated forgot-password requests submitted to their managing Agent.
    """
    class Status(models.TextChoices):
        PENDING = 'pending', _('Pending')
        COMPLETED = 'completed', _('Completed')
        REJECTED = 'rejected', _('Rejected')

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='user_password_reset_requests',
        verbose_name=_("Requesting User")
    )
    agent = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='agent_managed_password_reset_requests',
        verbose_name=_("Managing Agent")
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
        verbose_name=_("Request Status")
    )
    notes = models.TextField(blank=True, default='')
    requested_at = models.DateTimeField(default=timezone.now, db_index=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-requested_at']
        verbose_name = _('Password Reset Request')
        verbose_name_plural = _('Password Reset Requests')

    def __str__(self):
        return f"[{self.status.upper()}] Reset for {self.user.username} by Agent {self.agent.username}"
