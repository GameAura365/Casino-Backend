"""
Serializers for Admin and Agent Management.
Provides dedicated validation and serialization for both administrative and agent workflows.
"""
import re
from decimal import Decimal
from django.contrib.auth import get_user_model
from rest_framework import serializers
from .models import AgentProfile, AgentCoinRequest, AgentPasswordResetRequest, AgentSession
from apps.accounts.models import UserProfile

User = get_user_model()
PHONE_REGEX = re.compile(r'^\+?[1-9]\d{7,14}$')


def validate_password_strength(password):
    if len(password) < 8:
        raise serializers.ValidationError("Password must be at least 8 characters long.")
    if not any(char.isdigit() for char in password):
        raise serializers.ValidationError("Password must contain at least one numeric digit.")
    if not any(char.isalpha() for char in password):
        raise serializers.ValidationError("Password must contain at least one letter.")
    return password


# ============================================================================
# 1. Admin Functionality Serializers
# ============================================================================

class AdminCreateAgentSerializer(serializers.Serializer):
    """
    Admin functionality: Create a new Agent.
    """
    name = serializers.CharField(max_length=150, required=True)
    username = serializers.CharField(max_length=150, required=False, allow_blank=True)
    email = serializers.EmailField(required=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    mobile = serializers.CharField(max_length=20, required=False, allow_blank=True)
    coins = serializers.DecimalField(max_digits=15, decimal_places=2, required=False, default=Decimal('0.00'))
    password = serializers.CharField(write_only=True, required=False, allow_blank=True, style={'input_type': 'password'})
    confirm_password = serializers.CharField(write_only=True, required=False, allow_blank=True, style={'input_type': 'password'})
    commission_percentage = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, default=Decimal('5.00')
    )
    agent_code = serializers.CharField(max_length=20, required=False, allow_blank=True)
    parent_agent_code = serializers.CharField(max_length=20, required=False, allow_blank=True)
    can_manage_user_status = serializers.BooleanField(required=False, default=True)
    max_users_limit = serializers.IntegerField(required=False, default=1000)
    notes = serializers.CharField(required=False, allow_blank=True)

    def validate_username(self, value):
        if not value:
            return value
        cleaned = value.strip().lower()
        if len(cleaned) < 3:
            raise serializers.ValidationError("Username must be at least 3 characters long.")
        if User.objects.filter(username__iexact=cleaned).exists():
            raise serializers.ValidationError("An account with this username already exists.")
        return cleaned

    def validate_email(self, value):
        cleaned = value.strip().lower()
        if User.objects.filter(email__iexact=cleaned).exists():
            raise serializers.ValidationError("An account with this email address already exists.")
        return cleaned

    def validate_phone(self, value):
        if not value:
            return value
        cleaned = value.strip().replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
        if not PHONE_REGEX.match(cleaned):
            raise serializers.ValidationError("Enter a valid phone number (e.g. +919876543210).")
        if User.objects.filter(phone=cleaned).exists():
            raise serializers.ValidationError("An account with this phone number already exists.")
        return cleaned

    def validate_commission_percentage(self, value):
        if value < 0 or value > 100:
            raise serializers.ValidationError("Commission percentage must be between 0.00% and 100.00%.")
        return value

    def validate(self, attrs):
        # Resolve phone/mobile
        phone = attrs.get('phone') or attrs.get('mobile')
        if not phone or not str(phone).strip():
            raise serializers.ValidationError({"phone": "Phone/mobile number is required."})
        cleaned_phone = str(phone).strip().replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
        if not PHONE_REGEX.match(cleaned_phone):
            raise serializers.ValidationError({"phone": "Enter a valid phone number (e.g. 9876543210 or +919876543210)."})
        if User.objects.filter(phone=cleaned_phone).exists():
            raise serializers.ValidationError({"phone": "An account with this phone number already exists."})
        attrs['phone'] = cleaned_phone

        # Resolve username if omitted
        username = attrs.get('username')
        if not username or not str(username).strip():
            base_username = attrs['email'].split('@')[0].lower()
            candidate = re.sub(r'[^a-z0-9_]', '', base_username)
            if len(candidate) < 3:
                candidate = f"agent_{cleaned_phone[-6:]}"
            username = candidate
            counter = 1
            while User.objects.filter(username__iexact=username).exists():
                username = f"{candidate}{counter}"
                counter += 1
            attrs['username'] = username

        pwd = attrs.get('password')
        if not pwd or not str(pwd).strip():
            pwd = f"Agent@{cleaned_phone[-4:] if len(cleaned_phone) >= 4 else '2026'}"
            attrs['password'] = pwd
        else:
            confirm_pwd = attrs.get('confirm_password')
            if confirm_pwd and attrs['password'] != confirm_pwd:
                raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
            validate_password_strength(attrs['password'])
        return attrs


class AdminUpdateAgentSerializer(serializers.Serializer):
    """
    Admin functionality: Update Agent details and Admin Policies.
    """
    name = serializers.CharField(max_length=150, required=False)
    email = serializers.EmailField(required=False)
    phone = serializers.CharField(max_length=20, required=False)
    password = serializers.CharField(max_length=128, required=False, allow_blank=True, write_only=True)
    coins = serializers.DecimalField(max_digits=15, decimal_places=2, required=False)
    commission_percentage = serializers.DecimalField(max_digits=5, decimal_places=2, required=False)
    parent_agent_code = serializers.CharField(max_length=20, required=False, allow_blank=True, allow_null=True)
    can_manage_user_status = serializers.BooleanField(required=False)
    max_users_limit = serializers.IntegerField(required=False)
    notes = serializers.CharField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)
    status = serializers.ChoiceField(choices=['ACTIVE', 'INACTIVE', 'SUSPENDED'], required=False)


class AdminToggleAgentStatusSerializer(serializers.Serializer):
    """
    Admin functionality: Activate or deactivate agent account.
    """
    is_active = serializers.BooleanField(
        required=False,
        help_text="Optional boolean. If omitted, the agent's current active status will be toggled."
    )
    status = serializers.ChoiceField(
        choices=['ACTIVE', 'INACTIVE', 'SUSPENDED'],
        required=False,
        help_text="Explicit status transition (ACTIVE, INACTIVE, SUSPENDED)"
    )


class AdminDirectResetPasswordSerializer(serializers.Serializer):
    """
    Admin functionality: Directly reset an agent's password from admin panel.
    """
    new_password = serializers.CharField(
        required=False,
        allow_blank=True,
        write_only=True,
        style={'input_type': 'password'},
        help_text="Optional new password. If omitted, a secure temporary password will be auto-generated."
    )

    def validate_new_password(self, value):
        if value:
            validate_password_strength(value)
        return value


class AdminAgentListSerializer(serializers.ModelSerializer):
    """
    Admin functionality: Summary view for listing all agents.
    """
    agent_code = serializers.CharField(source='agent_profile.agent_code', read_only=True)
    commission_percentage = serializers.DecimalField(
        source='agent_profile.commission_percentage', max_digits=5, decimal_places=2, read_only=True
    )
    total_commission_earned = serializers.DecimalField(
        source='agent_profile.total_commission_earned', max_digits=15, decimal_places=2, read_only=True
    )
    downline_users_count = serializers.IntegerField(source='agent_profile.downline_users_count', read_only=True)
    can_manage_user_status = serializers.BooleanField(source='agent_profile.can_manage_user_status', read_only=True)
    parent_agent_code = serializers.CharField(source='agent_profile.parent_agent.agent_code', read_only=True)
    status = serializers.CharField(source='agent_profile.status', read_only=True)
    is_first_login = serializers.BooleanField(read_only=True)
    must_change_password = serializers.BooleanField(read_only=True)
    mobile = serializers.CharField(source='phone', read_only=True)
    coins = serializers.SerializerMethodField()
    suspended_coins = serializers.DecimalField(
        source='agent_profile.suspended_coins', max_digits=15, decimal_places=2, read_only=True, default=Decimal('0.00')
    )

    class Meta:
        model = User
        fields = (
            'id',
            'name',
            'username',
            'email',
            'phone',
            'mobile',
            'coins',
            'suspended_coins',
            'agent_code',
            'commission_percentage',
            'total_commission_earned',
            'downline_users_count',
            'can_manage_user_status',
            'parent_agent_code',
            'status',
            'is_active',
            'is_first_login',
            'must_change_password',
            'created_at',
        )

    def get_coins(self, obj):
        if hasattr(obj, 'wallet'):
            return float(obj.wallet.available_coins)
        return 0.0


class AdminAgentDetailSerializer(serializers.ModelSerializer):
    """
    Admin functionality: Comprehensive individual agent detail view.
    """
    agent_profile = serializers.SerializerMethodField()
    wallet_balance = serializers.SerializerMethodField()
    recent_downline_users = serializers.SerializerMethodField()
    is_first_login = serializers.BooleanField(read_only=True)
    must_change_password = serializers.BooleanField(read_only=True)
    last_login = serializers.DateTimeField(read_only=True)

    class Meta:
        model = User
        fields = (
            'id',
            'name',
            'username',
            'email',
            'phone',
            'role',
            'is_active',
            'is_verified',
            'is_first_login',
            'must_change_password',
            'last_login',
            'agent_profile',
            'wallet_balance',
            'recent_downline_users',
            'created_at',
            'updated_at',
        )

    def get_agent_profile(self, obj):
        if hasattr(obj, 'agent_profile'):
            ap = obj.agent_profile
            return {
                'agent_code': ap.agent_code,
                'status': ap.status,
                'created_by': {
                    'id': ap.created_by.id,
                    'username': ap.created_by.username,
                    'name': ap.created_by.name,
                } if ap.created_by else None,
                'commission_percentage': str(ap.commission_percentage),
                'total_commission_earned': str(ap.total_commission_earned),
                'parent_agent_code': ap.parent_agent.agent_code if ap.parent_agent else None,
                'sub_agents_count': ap.sub_agents_count,
                'downline_users_count': ap.downline_users_count,
                'can_manage_user_status': ap.can_manage_user_status,
                'max_users_limit': ap.max_users_limit,
                'notes': ap.notes,
                'is_active': ap.is_active,
                'updated_at': ap.updated_at,
            }
        return None

    def get_wallet_balance(self, obj):
        from apps.wallets.services import WalletService
        wallet = WalletService.get_or_create_wallet(obj)
        wallet.refresh_from_db()
        return {
            'total_coins': str(wallet.total_balance),
            'available_coins': str(wallet.available_coins),
            'locked_coins': str(wallet.locked_coins),
            'is_locked': wallet.is_locked,
        }

    def get_recent_downline_users(self, obj):
        users = obj.registered_users.select_related('user').order_by('-created_at')[:10]
        return [
            {
                'id': up.user.id,
                'name': up.user.name,
                'username': up.user.username,
                'email': up.user.email,
                'phone': up.user.phone,
                'is_active': up.user.is_active,
                'created_at': up.user.created_at,
            }
            for up in users
        ]


# ============================================================================
# 2. Agent Authentication, Password Reset & Session Serializers
# ============================================================================

class AgentLoginSerializer(serializers.Serializer):
    """
    Agent login serializer: Accepts username, agent code, email, or phone number in login fields.
    """
    username_or_phone = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Agent Username or Phone Number"
    )
    username_or_email = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Agent Username or Email"
    )
    identifier = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Alias for username/email/phone/agent_code"
    )
    username = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Agent Username"
    )
    email = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Agent Email"
    )
    mobile = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Agent Mobile"
    )
    phone = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Agent Phone"
    )
    agent_code = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Agent Code"
    )
    name = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Agent Full Name"
    )
    password = serializers.CharField(
        required=True,
        write_only=True,
        style={'input_type': 'password'}
    )

    def validate(self, attrs):
        id_val = (
            attrs.get('username_or_phone')
            or attrs.get('username_or_email')
            or attrs.get('identifier')
            or attrs.get('username')
            or attrs.get('email')
            or attrs.get('mobile')
            or attrs.get('phone')
            or attrs.get('agent_code')
            or attrs.get('name')
        )
        if not id_val or not str(id_val).strip():
            raise serializers.ValidationError({"username_or_phone": "Please provide your username, phone number, or agent code."})
        attrs['resolved_identifier'] = str(id_val).strip()
        return attrs


class AgentChangePasswordSerializer(serializers.Serializer):
    """
    Agent password change serializer.
    Supports:
    1. First login / mandatory change via password_change_token
    2. Admin approved reset via reset_token
    3. Normal authenticated password change via old_password
    """
    password_change_token = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Restricted token received during first-time or forced login"
    )
    reset_token = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="One-time reset token from admin approval"
    )
    old_password = serializers.CharField(
        required=False,
        allow_blank=True,
        write_only=True,
        style={'input_type': 'password'}
    )
    new_password = serializers.CharField(
        required=True,
        write_only=True,
        style={'input_type': 'password'},
        help_text="Minimum 8 characters with at least one letter and one number"
    )
    confirm_password = serializers.CharField(
        required=False,
        allow_blank=True,
        write_only=True,
        style={'input_type': 'password'}
    )

    def validate(self, attrs):
        new_pwd = attrs.get('new_password')
        confirm_pwd = attrs.get('confirm_password')
        if confirm_pwd and new_pwd != confirm_pwd:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        validate_password_strength(new_pwd)
        return attrs


class AgentForgotPasswordSerializer(serializers.Serializer):
    """
    Agent forgot-password request serializer.
    """
    username_or_phone = serializers.CharField(
        required=True,
        help_text="Agent username or phone number"
    )

    def validate_username_or_phone(self, value):
        val = str(value).strip()
        if not val:
            raise serializers.ValidationError("Username or phone number is required.")
        return val


class AgentPasswordResetRequestSerializer(serializers.ModelSerializer):
    """
    Serializer for Admin viewing Agent Password Reset Requests and audit history.
    Never exposes temporary password hash or sensitive credentials.
    """
    agent_id = serializers.IntegerField(source='agent.id', read_only=True)
    agent_name = serializers.CharField(source='agent.name', read_only=True)
    agent_username = serializers.CharField(source='agent.username', read_only=True)
    agent_phone = serializers.CharField(source='agent.phone', read_only=True)
    agent_email = serializers.CharField(source='agent.email', read_only=True)
    reviewed_by_id = serializers.IntegerField(source='reviewed_by.id', read_only=True)
    reviewed_by_username = serializers.CharField(source='reviewed_by.username', read_only=True)

    class Meta:
        model = AgentPasswordResetRequest
        fields = (
            'id',
            'agent_id',
            'agent_name',
            'agent_username',
            'agent_phone',
            'agent_email',
            'request_status',
            'requested_at',
            'reviewed_by_id',
            'reviewed_by_username',
            'reviewed_at',
            'rejection_reason',
            'reset_completed_at',
            'is_used',
        )
        read_only_fields = fields


class AdminRejectAgentResetSerializer(serializers.Serializer):
    """Admin functionality: Reject an agent password reset request with optional reason."""
    rejection_reason = serializers.CharField(
        required=False,
        allow_blank=True,
        default="Identity verification failed by administrator."
    )


class AgentLogoutSerializer(serializers.Serializer):
    """Agent logout: blacklists refresh token."""
    refresh_token = serializers.CharField(required=True, help_text="JWT refresh token to invalidate")


# ============================================================================
# 2. Agent Self & Downline Management Serializers
# ============================================================================

class AgentSelfProfileSerializer(serializers.ModelSerializer):
    """
    Agent functionality: Agent views their own profile and metrics.
    """
    agent_code = serializers.CharField(source='agent_profile.agent_code', read_only=True)
    commission_percentage = serializers.DecimalField(
        source='agent_profile.commission_percentage', max_digits=5, decimal_places=2, read_only=True
    )
    total_commission_earned = serializers.DecimalField(
        source='agent_profile.total_commission_earned', max_digits=15, decimal_places=2, read_only=True
    )
    downline_users_count = serializers.IntegerField(source='agent_profile.downline_users_count', read_only=True)
    sub_agents_count = serializers.IntegerField(source='agent_profile.sub_agents_count', read_only=True)
    can_manage_user_status = serializers.BooleanField(source='agent_profile.can_manage_user_status', read_only=True)
    parent_agent_code = serializers.CharField(source='agent_profile.parent_agent.agent_code', read_only=True)
    wallet_balance = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            'id',
            'name',
            'username',
            'email',
            'phone',
            'role',
            'agent_code',
            'commission_percentage',
            'total_commission_earned',
            'downline_users_count',
            'sub_agents_count',
            'can_manage_user_status',
            'parent_agent_code',
            'wallet_balance',
            'is_active',
            'created_at',
        )

    def get_wallet_balance(self, obj):
        from apps.wallets.services import WalletService
        wallet = WalletService.get_or_create_wallet(obj)
        wallet.refresh_from_db()
        return {
            'total_coins': str(wallet.total_balance),
            'available_coins': str(wallet.available_coins),
            'locked_coins': str(wallet.locked_coins),
            'is_locked': wallet.is_locked,
        }


class AgentCreateUserSerializer(serializers.Serializer):
    """
    Agent functionality 1 & 2:
    Agent registers an individual player under their agency.
    If password is not provided, automatically generates a strong temporary password.
    Phone is optional; if omitted, generates a unique placeholder.
    """
    name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    firstName = serializers.CharField(max_length=150, required=False, allow_blank=True)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    username = serializers.CharField(max_length=150, required=False, allow_blank=True)
    email = serializers.EmailField(required=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    mobile = serializers.CharField(max_length=20, required=False, allow_blank=True)
    coins = serializers.DecimalField(max_digits=15, decimal_places=2, required=False, default=Decimal('0.00'))
    password = serializers.CharField(write_only=True, required=False, allow_blank=True, style={'input_type': 'password'})
    confirm_password = serializers.CharField(write_only=True, required=False, allow_blank=True, style={'input_type': 'password'})

    def validate_username(self, value):
        if not value:
            return value
        cleaned = value.strip().lower()
        if len(cleaned) < 3:
            raise serializers.ValidationError("Username must be at least 3 characters long.")
        if User.objects.filter(username__iexact=cleaned).exists():
            raise serializers.ValidationError("A player with this username already exists.")
        return cleaned

    def validate_email(self, value):
        cleaned = value.strip().lower()
        if User.objects.filter(email__iexact=cleaned).exists():
            raise serializers.ValidationError("A player with this email address already exists.")
        return cleaned

    def validate_phone(self, value):
        if not value:
            return value
        cleaned = value.strip().replace(" ", "").replace("-", "")
        if not PHONE_REGEX.match(cleaned):
            raise serializers.ValidationError("Enter a valid phone number (e.g. +919876543210).")
        if User.objects.filter(phone=cleaned).exists():
            raise serializers.ValidationError("A player with this phone number already exists.")
        return cleaned

    def validate(self, attrs):
        import random
        from apps.accounts.utils import generate_temporary_password

        # Resolve name
        name = attrs.get('name') or attrs.get('firstName') or attrs.get('first_name') or ''
        if not name.strip():
            name = attrs.get('email', '').split('@')[0].capitalize()
        attrs['name'] = name.strip()

        # Resolve phone (optional)
        phone = attrs.get('phone') or attrs.get('mobile')
        if not phone or not str(phone).strip():
            while True:
                candidate_phone = f"+9198{random.randint(10000000, 99999999)}"
                if not User.objects.filter(phone=candidate_phone).exists():
                    cleaned_phone = candidate_phone
                    break
        else:
            cleaned_phone = str(phone).strip().replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
            if not PHONE_REGEX.match(cleaned_phone):
                raise serializers.ValidationError({"phone": "Enter a valid phone number (e.g. 9876543210 or +919876543210)."})
            if User.objects.filter(phone=cleaned_phone).exists():
                raise serializers.ValidationError({"phone": "A player with this phone number already exists."})
        attrs['phone'] = cleaned_phone

        # Resolve username
        username = attrs.get('username')
        if not username or not str(username).strip():
            base_username = attrs['email'].split('@')[0].lower()
            candidate = re.sub(r'[^a-z0-9_]', '', base_username)
            if len(candidate) < 3:
                candidate = f"player_{cleaned_phone[-6:]}"
            username = candidate
            counter = 1
            while User.objects.filter(username__iexact=username).exists():
                username = f"{candidate}{counter}"
                counter += 1
            attrs['username'] = username

        # Resolve password & temporary password
        password = attrs.get('password')
        if not password or not str(password).strip():
            temp_pwd = generate_temporary_password()
            attrs['password'] = temp_pwd
            attrs['temporary_password'] = temp_pwd
        else:
            confirm_pwd = attrs.get('confirm_password')
            if confirm_pwd and attrs['password'] != confirm_pwd:
                raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
            validate_password_strength(attrs['password'])
            attrs['temporary_password'] = attrs['password']

        return attrs


class AgentBulkCreateUserSerializer(serializers.Serializer):
    """
    Agent functionality 1 (Bulk):
    Agent can onboard multiple players in one batch payload.
    """
    users = AgentCreateUserSerializer(many=True, required=True)

    def validate_users(self, value):
        if not value:
            raise serializers.ValidationError("The 'users' list must contain at least one user payload.")
        if len(value) > 100:
            raise serializers.ValidationError("Cannot create more than 100 users in a single batch request.")
        return value


class AgentUpdateUserSerializer(serializers.Serializer):
    """
    Agent functionality 6:
    Agent updates permitted user details for downline players only.
    Permitted: name, phone, city, state, date_of_birth, bio, coins, password.
    Prohibited: username, email, role, is_verified.
    """
    name = serializers.CharField(max_length=150, required=False)
    phone = serializers.CharField(max_length=20, required=False)
    city = serializers.CharField(max_length=100, required=False, allow_blank=True)
    state = serializers.CharField(max_length=100, required=False, allow_blank=True)
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    bio = serializers.CharField(max_length=250, required=False, allow_blank=True)
    coins = serializers.DecimalField(max_digits=15, decimal_places=2, required=False)
    password = serializers.CharField(max_length=128, required=False, allow_blank=True)


class AgentToggleUserStatusSerializer(serializers.Serializer):
    """
    Agent functionality 7:
    Agent can activate or deactivate users according to admin policy.
    """
    is_active = serializers.BooleanField(
        required=False,
        help_text="Optional boolean. If omitted, flips the player's active status."
    )
    reason = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        help_text="Audit reason for status change"
    )


class AgentDownlineUserListSerializer(serializers.ModelSerializer):
    """
    Agent functionality 3 & 4:
    List view for all downline players with search support.
    """
    wallet_coins = serializers.SerializerMethodField()
    kyc_status = serializers.CharField(source='user_profile.kyc_status', read_only=True)
    city = serializers.CharField(source='user_profile.city', read_only=True)
    state = serializers.CharField(source='user_profile.state', read_only=True)

    class Meta:
        model = User
        fields = (
            'id',
            'name',
            'username',
            'email',
            'phone',
            'is_active',
            'is_verified',
            'wallet_coins',
            'kyc_status',
            'city',
            'state',
            'created_at',
        )

    def get_wallet_coins(self, obj):
        if hasattr(obj, 'wallet'):
            return str(obj.wallet.total_balance)
        return "0.00"


class AgentDownlineUserDetailSerializer(serializers.ModelSerializer):
    """
    Agent functionality 5:
    View individual downline player details.
    """
    wallet_balance = serializers.SerializerMethodField()
    profile = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            'id',
            'name',
            'username',
            'email',
            'phone',
            'role',
            'is_active',
            'is_verified',
            'wallet_balance',
            'profile',
            'created_at',
            'updated_at',
        )

    def get_wallet_balance(self, obj):
        from apps.wallets.services import WalletService
        wallet = WalletService.get_or_create_wallet(obj)
        wallet.refresh_from_db()
        return {
            'total_coins': str(wallet.total_balance),
            'available_coins': str(wallet.available_coins),
            'locked_coins': str(wallet.locked_coins),
            'is_locked': wallet.is_locked,
        }

    def get_profile(self, obj):
        if hasattr(obj, 'user_profile'):
            up = obj.user_profile
            return {
                'avatar': up.avatar.url if up.avatar else None,
                'date_of_birth': up.date_of_birth,
                'city': up.city,
                'state': up.state,
                'kyc_status': up.kyc_status,
                'bio': up.bio,
                'status_reason': up.status_reason,
                'status_updated_at': up.status_updated_at,
            }
        return None


# ============================================================================
# 3. Agent Coin Purchase Module Serializers
# ============================================================================

class AgentCoinRequestCreateSerializer(serializers.Serializer):
    """
    Business flow 1 & 2:
    Agent enters coins required and optional deposit details.
    """
    amount = serializers.DecimalField(
        max_digits=15,
        decimal_places=2,
        required=True,
        min_value=Decimal('1.00'),
        help_text="Number of coins required (must be >= 1.00)"
    )
    payment_reference = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        help_text="External payment/wire reference or deposit receipt number"
    )
    payment_mode = serializers.CharField(
        max_length=50,
        required=False,
        default="BANK_TRANSFER",
        help_text="Payment mode (e.g. BANK_TRANSFER, UPI, CASH, CRYPTO)"
    )
    agent_notes = serializers.CharField(
        max_length=1000,
        required=False,
        allow_blank=True,
        help_text="Optional remarks for the administrator"
    )
    note = serializers.CharField(
        max_length=1000,
        required=False,
        allow_blank=True,
        help_text="Alias for agent_notes from frontend"
    )

    def validate(self, attrs):
        if not attrs.get('agent_notes') and attrs.get('note'):
            attrs['agent_notes'] = attrs['note'].strip()
        if not attrs.get('payment_reference') and attrs.get('agent_notes'):
            attrs['payment_reference'] = attrs['agent_notes'][:100]
        return attrs


class AgentCoinRequestListSerializer(serializers.ModelSerializer):
    """
    Compact list view of agent coin purchase requests.
    """
    agent_id = serializers.IntegerField(source='agent.id', read_only=True)
    agent_username = serializers.CharField(source='agent.username', read_only=True)
    agent_name = serializers.CharField(source='agent.name', read_only=True)
    agent_code = serializers.CharField(source='agent.agent_profile.agent_code', read_only=True)
    notes = serializers.CharField(source='agent_notes', read_only=True)
    admin_remarks = serializers.CharField(read_only=True)
    processed_by_username = serializers.CharField(source='processed_by.username', read_only=True)

    class Meta:
        model = AgentCoinRequest
        fields = (
            'id',
            'request_id',
            'agent_id',
            'agent_username',
            'agent_name',
            'agent_code',
            'amount',
            'status',
            'payment_mode',
            'payment_reference',
            'notes',
            'agent_notes',
            'admin_remarks',
            'processed_by_username',
            'processed_at',
            'created_at',
        )
        read_only_fields = fields


class AgentCoinRequestDetailSerializer(serializers.ModelSerializer):
    """
    Detailed view of an individual coin purchase request.
    Includes agent account details, payment metadata, and admin audit remarks.
    """
    agent_id = serializers.IntegerField(source='agent.id', read_only=True)
    agent_username = serializers.CharField(source='agent.username', read_only=True)
    agent_email = serializers.CharField(source='agent.email', read_only=True)
    agent_phone = serializers.CharField(source='agent.phone', read_only=True)
    agent_code = serializers.CharField(source='agent.agent_profile.agent_code', read_only=True)
    current_wallet_balance = serializers.SerializerMethodField()
    processed_by_username = serializers.CharField(source='processed_by.username', read_only=True)

    class Meta:
        model = AgentCoinRequest
        fields = (
            'id',
            'request_id',
            'agent_id',
            'agent_username',
            'agent_email',
            'agent_phone',
            'agent_code',
            'amount',
            'status',
            'payment_mode',
            'payment_reference',
            'agent_notes',
            'processed_by_username',
            'processed_at',
            'admin_remarks',
            'current_wallet_balance',
            'created_at',
            'updated_at',
        )
        read_only_fields = fields

    def get_current_wallet_balance(self, obj):
        if hasattr(obj.agent, 'wallet'):
            w = obj.agent.wallet
            return {
                'available_coins': str(w.available_coins),
                'locked_coins': str(w.locked_coins),
                'total_balance': str(w.total_balance),
            }
        return None


class AdminApproveCoinRequestSerializer(serializers.Serializer):
    """
    Business flow 5: Admin approves coin request with optional audit remarks.
    """
    admin_remarks = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        help_text="Optional remarks/notes on approving this request"
    )
    reason = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        help_text="Reason alias from frontend"
    )
    notes = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        help_text="Notes alias from frontend"
    )
    amount = serializers.DecimalField(
        max_digits=15,
        decimal_places=2,
        required=False,
        min_value=Decimal('1.00'),
        help_text="Optional adjusted coins amount sent by admin"
    )

    def validate(self, attrs):
        if not attrs.get('admin_remarks'):
            attrs['admin_remarks'] = (attrs.get('notes') or attrs.get('reason') or '').strip()
        return attrs


class AdminRejectCoinRequestSerializer(serializers.Serializer):
    """
    Business flow 5: Admin rejects coin request with mandatory rejection reason.
    """
    admin_remarks = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        help_text="Reason for rejecting this coin purchase request"
    )
    reason = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        help_text="Reason alias from frontend"
    )
    notes = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        help_text="Notes alias from frontend"
    )

    def validate(self, attrs):
        remarks = attrs.get('admin_remarks') or attrs.get('reason') or attrs.get('notes')
        if not remarks or not str(remarks).strip():
            attrs['admin_remarks'] = "Coin purchase request rejected by administrator."
        else:
            attrs['admin_remarks'] = str(remarks).strip()
        return attrs
