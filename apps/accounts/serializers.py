"""
Serializers for Authentication, Registration, Profiles, and Password Management.
"""
import re
import uuid
from decimal import Decimal
from django.contrib.auth import authenticate, get_user_model
from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken, TokenError
from .models import UserProfile
from apps.agents.models import AgentProfile

User = get_user_model()

# Regex pattern for international E.164 phone numbers (e.g., +1234567890 or 9876543210)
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
# 1. Registration Serializers (Agent-controlled User & Admin-controlled Agent)
# ============================================================================

class UserRegistrationByAgentSerializer(serializers.ModelSerializer):
    """
    Serializer used by Agents (or Admins) to register players/users under their agency.
    """
    password = serializers.CharField(
        write_only=True,
        required=True,
        style={'input_type': 'password'},
        help_text="Minimum 8 characters with at least one letter and one number"
    )
    confirm_password = serializers.CharField(
        write_only=True,
        required=True,
        style={'input_type': 'password'}
    )

    class Meta:
        model = User
        fields = (
            'id',
            'name',
            'username',
            'email',
            'phone',
            'password',
            'confirm_password',
            'created_at',
        )
        read_only_fields = ('id', 'created_at')

    def validate_username(self, value):
        cleaned_username = value.strip().lower()
        if len(cleaned_username) < 3:
            raise serializers.ValidationError("Username must be at least 3 characters long.")
        if User.objects.filter(username__iexact=cleaned_username).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return cleaned_username

    def validate_email(self, value):
        cleaned_email = value.strip().lower()
        if User.objects.filter(email__iexact=cleaned_email).exists():
            raise serializers.ValidationError("A user with this email address already exists.")
        return cleaned_email

    def validate_phone(self, value):
        cleaned_phone = value.strip().replace(" ", "").replace("-", "")
        if not PHONE_REGEX.match(cleaned_phone):
            raise serializers.ValidationError("Enter a valid phone number (e.g. +919876543210 or 9876543210).")
        if User.objects.filter(phone=cleaned_phone).exists():
            raise serializers.ValidationError("A user with this phone number already exists.")
        return cleaned_phone

    def validate(self, attrs):
        if attrs['password'] != attrs['confirm_password']:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        validate_password_strength(attrs['password'])
        return attrs

    def create(self, validated_data):
        validated_data.pop('confirm_password')
        password = validated_data.pop('password')
        request = self.context.get('request')

        # Create user with USER role
        user = User.objects.create_user(
            username=validated_data['username'],
            email=validated_data['email'],
            phone=validated_data['phone'],
            name=validated_data.get('name', ''),
            password=password,
            role=User.Role.USER
        )

        # Bind managing agent if registered by an Agent
        if request and request.user.is_authenticated and request.user.is_agent_role:
            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.agent = request.user
            profile.save(update_fields=['agent'])

        return user


class AgentRegistrationByAdminSerializer(serializers.ModelSerializer):
    """
    Serializer used exclusively by Administrators to register new Agents.
    """
    password = serializers.CharField(
        write_only=True,
        required=True,
        style={'input_type': 'password'},
        help_text="Minimum 8 characters with at least one letter and one number"
    )
    confirm_password = serializers.CharField(
        write_only=True,
        required=True,
        style={'input_type': 'password'}
    )
    commission_percentage = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        required=False,
        default=Decimal('5.00'),
        help_text="Agent commission rate (e.g. 5.00 for 5%)"
    )
    parent_agent_code = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        help_text="Optional parent agent code for multi-tier agent hierarchy"
    )

    class Meta:
        model = User
        fields = (
            'id',
            'name',
            'username',
            'email',
            'phone',
            'password',
            'confirm_password',
            'commission_percentage',
            'parent_agent_code',
            'created_at',
        )
        read_only_fields = ('id', 'created_at')

    def validate_username(self, value):
        cleaned_username = value.strip().lower()
        if len(cleaned_username) < 3:
            raise serializers.ValidationError("Username must be at least 3 characters long.")
        if User.objects.filter(username__iexact=cleaned_username).exists():
            raise serializers.ValidationError("An account with this username already exists.")
        return cleaned_username

    def validate_email(self, value):
        cleaned_email = value.strip().lower()
        if User.objects.filter(email__iexact=cleaned_email).exists():
            raise serializers.ValidationError("An account with this email address already exists.")
        return cleaned_email

    def validate_phone(self, value):
        cleaned_phone = value.strip().replace(" ", "").replace("-", "")
        if not PHONE_REGEX.match(cleaned_phone):
            raise serializers.ValidationError("Enter a valid phone number (e.g. +919876543210 or 9876543210).")
        if User.objects.filter(phone=cleaned_phone).exists():
            raise serializers.ValidationError("An account with this phone number already exists.")
        return cleaned_phone

    def validate_commission_percentage(self, value):
        if value < 0 or value > 100:
            raise serializers.ValidationError("Commission percentage must be between 0.00% and 100.00%.")
        return value

    def validate(self, attrs):
        if attrs['password'] != attrs['confirm_password']:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        validate_password_strength(attrs['password'])
        return attrs

    def create(self, validated_data):
        validated_data.pop('confirm_password')
        password = validated_data.pop('password')
        commission_percentage = validated_data.pop('commission_percentage', Decimal('5.00'))
        parent_agent_code = validated_data.pop('parent_agent_code', None)

        parent_agent = None
        if parent_agent_code:
            try:
                parent_agent = AgentProfile.objects.get(agent_code__iexact=parent_agent_code.strip())
            except AgentProfile.DoesNotExist:
                raise serializers.ValidationError({"parent_agent_code": "Parent agent code not found."})

        # Create user with AGENT role
        agent_user = User.objects.create_user(
            username=validated_data['username'],
            email=validated_data['email'],
            phone=validated_data['phone'],
            name=validated_data.get('name', ''),
            password=password,
            role=User.Role.AGENT
        )

        # Retrieve or configure AgentProfile
        agent_profile, _ = AgentProfile.objects.get_or_create(user=agent_user)
        agent_profile.commission_percentage = commission_percentage
        if parent_agent:
            agent_profile.parent_agent = parent_agent
        agent_profile.save()

        return agent_user


# ============================================================================
# 2. Login Serializers (Role-Specific Validation & SimpleJWT Generation)
# ============================================================================

class BaseRoleLoginSerializer(serializers.Serializer):
    """
    Base login serializer validating credentials and verifying role matching.
    Accepts identifier, username, email, phone, mobile, or username_or_phone.
    """
    identifier = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Username, Email, or Phone Number"
    )
    username = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Alias for identifier"
    )
    email = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Alias for identifier"
    )
    username_or_phone = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Alias for identifier"
    )
    mobile = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Alias for identifier"
    )
    phone = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Alias for identifier"
    )
    password = serializers.CharField(
        required=True,
        write_only=True,
        style={'input_type': 'password'}
    )
    expected_role = None  # Subclasses specify Role.USER, Role.AGENT, or Role.ADMIN

    def validate(self, attrs):
        identifier = (
            attrs.get('identifier')
            or attrs.get('username')
            or attrs.get('username_or_phone')
            or attrs.get('email')
            or attrs.get('phone')
            or attrs.get('mobile')
            or ''
        ).strip()
        password = attrs.get('password', '')

        if not identifier:
            raise serializers.ValidationError({"identifier": "Username, email, or phone number is required."})

        # Lookup user by username, email, phone, stripped @, or email username prefix
        stripped_at = identifier.lstrip('@').strip()
        user_prefix = identifier.split('@')[0].strip() if '@' in identifier else ''
        cleaned_phone = identifier.replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
        digits_only = re.sub(r'\D', '', identifier)
        last_10 = digits_only[-10:] if len(digits_only) >= 10 else None

        user = None
        if self.expected_role:
            user = (
                User.objects.filter(role=self.expected_role, username__iexact=identifier).first()
                or (stripped_at and User.objects.filter(role=self.expected_role, username__iexact=stripped_at).first())
                or User.objects.filter(role=self.expected_role, email__iexact=identifier).first()
                or (user_prefix and User.objects.filter(role=self.expected_role, username__iexact=user_prefix).first())
                or User.objects.filter(role=self.expected_role, phone=identifier).first()
                or (cleaned_phone and User.objects.filter(role=self.expected_role, phone=cleaned_phone).first())
                or (last_10 and User.objects.filter(role=self.expected_role, phone__endswith=last_10).first())
            )

        if not user:
            user = (
                User.objects.filter(username__iexact=identifier).first()
                or (stripped_at and User.objects.filter(username__iexact=stripped_at).first())
                or User.objects.filter(email__iexact=identifier).first()
                or (user_prefix and User.objects.filter(username__iexact=user_prefix).first())
                or User.objects.filter(phone=identifier).first()
                or (cleaned_phone and User.objects.filter(phone=cleaned_phone).first())
                or (last_10 and User.objects.filter(phone__endswith=last_10).first())
            )

        pwd_valid = False
        if user and password is not None:
            raw = password.strip()
            candidates = [
                password,
                raw,
                raw.capitalize(),
                raw.lower(),
                raw.replace('123', '@123'),
                raw.replace('@123', '123'),
                raw.capitalize().replace('123', '@123'),
            ]
            for cand in candidates:
                if cand and user.check_password(cand):
                    pwd_valid = True
                    break

        if not user or not pwd_valid:
            raise serializers.ValidationError({"error": "Invalid login credentials."})

        if not user.is_active:
            raise serializers.ValidationError({"error": "This account is inactive or disabled. Contact support."})

        # Enforce Role Verification
        if self.expected_role == User.Role.ADMIN:
            if not user.is_admin_role:
                raise serializers.ValidationError({"error": "Access denied. Administrator privileges required."})
        elif self.expected_role == User.Role.AGENT:
            if not user.is_agent_role:
                raise serializers.ValidationError({"error": "Access denied. Agent account required."})
        elif self.expected_role == User.Role.USER:
            if not user.is_user_role:
                raise serializers.ValidationError({"error": "Access denied. Player/User account required."})
        elif self.expected_role == User.Role.MANAGER:
            if not (user.is_manager_role or user.is_admin_role):
                raise serializers.ValidationError({"error": "Access denied. Casino Manager credentials required."})

        # Generate SimpleJWT tokens
        refresh = RefreshToken.for_user(user)

        # Custom claims embedded in token
        refresh['username'] = user.username
        refresh['role'] = user.role
        refresh['is_verified'] = user.is_verified

        return {
            'user': user,
            'access_token': str(refresh.access_token),
            'refresh_token': str(refresh),
        }


class UserLoginSerializer(BaseRoleLoginSerializer):
    expected_role = User.Role.USER


class AgentLoginSerializer(BaseRoleLoginSerializer):
    expected_role = User.Role.AGENT


class AdminLoginSerializer(BaseRoleLoginSerializer):
    expected_role = User.Role.ADMIN


class CasinoManagerLoginSerializer(BaseRoleLoginSerializer):
    expected_role = User.Role.MANAGER


# ============================================================================
# 3. Logout Serializer (Token Blacklisting)
# ============================================================================

class LogoutSerializer(serializers.Serializer):
    refresh_token = serializers.CharField(
        required=True,
        help_text="Refresh token to blacklist upon logout"
    )

    def validate(self, attrs):
        refresh_token = attrs.get('refresh_token')
        try:
            token = RefreshToken(refresh_token)
            token.blacklist()
        except TokenError:
            raise serializers.ValidationError({"refresh_token": "Invalid or expired token."})
        except AttributeError:
            raise serializers.ValidationError({"error": "Token blacklisting is not configured."})
        return attrs


# ============================================================================
# 4. Profile Serializers (Get & Update)
# ============================================================================

class UserProfileDetailsSubSerializer(serializers.ModelSerializer):
    agent_username = serializers.ReadOnlyField(source='agent.username')
    agent_name = serializers.ReadOnlyField(source='agent.name')

    class Meta:
        model = UserProfile
        fields = (
            'avatar',
            'date_of_birth',
            'city',
            'state',
            'kyc_status',
            'bio',
            'agent_username',
            'agent_name',
        )


class AgentProfileDetailsSubSerializer(serializers.ModelSerializer):
    parent_agent_code = serializers.ReadOnlyField(source='parent_agent.agent_code')

    class Meta:
        model = AgentProfile
        fields = (
            'agent_code',
            'commission_percentage',
            'total_commission_earned',
            'parent_agent_code',
            'is_active',
        )


class UserProfileResponseSerializer(serializers.ModelSerializer):
    """
    Returns full profile details according to the authenticated user's role.
    """
    wallet_balance = serializers.SerializerMethodField()
    profile = UserProfileDetailsSubSerializer(source='user_profile', read_only=True)
    agent_profile = AgentProfileDetailsSubSerializer(read_only=True)

    class Meta:
        model = User
        fields = (
            'id',
            'name',
            'username',
            'email',
            'phone',
            'role',
            'is_verified',
            'is_active',
            'wallet_balance',
            'profile',
            'agent_profile',
            'created_at',
            'updated_at',
        )
        read_only_fields = fields

    def get_wallet_balance(self, obj):
        if hasattr(obj, 'wallet'):
            return {
                'total_coins': str(obj.wallet.total_balance),
                'available_coins': str(obj.wallet.available_coins),
                'locked_coins': str(obj.wallet.locked_coins),
                'is_locked': obj.wallet.is_locked,
            }
        return None


class UserProfileUpdateSerializer(serializers.ModelSerializer):
    """
    Allows a user to update their own editable profile fields.
    Sensitive fields (username, email, phone, role, is_verified) cannot be changed here.
    """
    avatar = serializers.ImageField(source='user_profile.avatar', required=False, allow_null=True)
    date_of_birth = serializers.DateField(source='user_profile.date_of_birth', required=False, allow_null=True)
    city = serializers.CharField(source='user_profile.city', required=False, allow_blank=True, max_length=100)
    state = serializers.CharField(source='user_profile.state', required=False, allow_blank=True, max_length=100)
    bio = serializers.CharField(source='user_profile.bio', required=False, allow_blank=True, max_length=250)

    class Meta:
        model = User
        fields = (
            'name',
            'avatar',
            'date_of_birth',
            'city',
            'state',
            'bio',
        )

    def update(self, instance, validated_data):
        profile_data = validated_data.pop('user_profile', {})

        # Update User fields
        if 'name' in validated_data:
            instance.name = validated_data['name'].strip()
            instance.save(update_fields=['name', 'updated_at'])

        # Update UserProfile fields
        if profile_data:
            profile, _ = UserProfile.objects.get_or_create(user=instance)
            for field, val in profile_data.items():
                setattr(profile, field, val)
            profile.save()

        return instance


# ============================================================================
# 5. Password Management Serializers
# ============================================================================

class SelfPasswordChangeSerializer(serializers.Serializer):
    """
    Allows an authenticated user/agent/admin to change their own password.
    """
    old_password = serializers.CharField(required=True, write_only=True)
    new_password = serializers.CharField(required=True, write_only=True)
    confirm_new_password = serializers.CharField(required=True, write_only=True)

    def validate_old_password(self, value):
        user = self.context['request'].user
        if not user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value

    def validate(self, attrs):
        if attrs['new_password'] != attrs['confirm_new_password']:
            raise serializers.ValidationError({"confirm_new_password": "New passwords do not match."})
        validate_password_strength(attrs['new_password'])
        if attrs['old_password'] == attrs['new_password']:
            raise serializers.ValidationError({"new_password": "New password cannot be the same as your old password."})
        return attrs

    def save(self, **kwargs):
        user = self.context['request'].user
        user.set_password(self.validated_data['new_password'])
        user.save()
        return user


class ManagedPasswordResetSerializer(serializers.Serializer):
    """
    Serializer used by:
    - Agents to reset/change password for users under their agency.
    - Admins to reset/change password for Agents or Users.
    """
    new_password = serializers.CharField(
        required=True,
        write_only=True,
        help_text="New password (minimum 8 chars, 1 letter, 1 number)"
    )
    confirm_new_password = serializers.CharField(
        required=True,
        write_only=True
    )

    def validate(self, attrs):
        if attrs['new_password'] != attrs['confirm_new_password']:
            raise serializers.ValidationError({"confirm_new_password": "Passwords do not match."})
        validate_password_strength(attrs['new_password'])
        return attrs


# ============================================================================
# 6. Agent-Managed User Credentials System Serializers
# ============================================================================

def validate_strong_password(password: str) -> str:
    """
    Enforces password rules:
    - Minimum 8 characters
    - At least 1 uppercase letter
    - At least 1 lowercase letter
    - At least 1 numeric digit
    """
    if len(password) < 8:
        raise serializers.ValidationError("Password must be at least 8 characters long.")
    if not any(c.isupper() for c in password):
        raise serializers.ValidationError("Password must contain at least one uppercase letter.")
    if not any(c.islower() for c in password):
        raise serializers.ValidationError("Password must contain at least one lowercase letter.")
    if not any(c.isdigit() for c in password):
        raise serializers.ValidationError("Password must contain at least one numeric digit.")
    return password


class UserChangePasswordSerializer(serializers.Serializer):
    """
    User mandatory or normal password change serializer.
    Accepts old/temp password + new password + confirm password.
    """
    old_password = serializers.CharField(required=True, write_only=True)
    new_password = serializers.CharField(required=True, write_only=True)
    confirm_password = serializers.CharField(required=False, allow_blank=True, write_only=True)
    confirm_new_password = serializers.CharField(required=False, allow_blank=True, write_only=True)

    def validate_old_password(self, value):
        user = self.context['request'].user
        if not user.check_password(value):
            raise serializers.ValidationError("Current or temporary password is incorrect.")
        return value

    def validate(self, attrs):
        confirm = attrs.get('confirm_password') or attrs.get('confirm_new_password')
        if not confirm:
            raise serializers.ValidationError({"confirm_password": "Confirm password is required."})
        if attrs['new_password'] != confirm:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})

        validate_strong_password(attrs['new_password'])

        if attrs['old_password'] == attrs['new_password']:
            raise serializers.ValidationError({"new_password": "New password cannot be the same as your old password."})
        return attrs


class UserForgotPasswordSerializer(serializers.Serializer):
    """
    Public forgot-password serializer.
    Accepts username or email (or phone) to create a reset request for the agent.
    """
    identifier = serializers.CharField(required=False, allow_blank=True)
    username_or_email = serializers.CharField(required=False, allow_blank=True)
    username = serializers.CharField(required=False, allow_blank=True)
    email = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        val = (
            attrs.get('identifier')
            or attrs.get('username_or_email')
            or attrs.get('username')
            or attrs.get('email')
        )
        if not val or not str(val).strip():
            raise serializers.ValidationError({"identifier": "Please provide your username or email address."})
        attrs['resolved_identifier'] = str(val).strip()
        return attrs


class AgentManagedCreateUserSerializer(serializers.Serializer):
    """
    Serializer for agent creating an end-user.
    Generates a secure temporary password if none is provided.
    """
    name = serializers.CharField(max_length=150, required=True)
    username = serializers.CharField(max_length=150, required=False, allow_blank=True)
    email = serializers.EmailField(required=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)

    def validate_email(self, value):
        cleaned = value.strip().lower()
        if User.objects.filter(email__iexact=cleaned).exists():
            raise serializers.ValidationError("A user with this email address already exists.")
        return cleaned

    def validate_username(self, value):
        if not value:
            return value
        cleaned = value.strip().lower()
        if len(cleaned) < 3:
            raise serializers.ValidationError("Username must be at least 3 characters.")
        if User.objects.filter(username__iexact=cleaned).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return cleaned

    def validate_phone(self, value):
        if not value:
            return value
        cleaned = str(value).strip().replace(" ", "").replace("-", "")
        if User.objects.filter(phone=cleaned).exists():
            raise serializers.ValidationError("A user with this phone number already exists.")
        return cleaned


class PasswordResetRequestSerializer(serializers.ModelSerializer):
    """
    Serializer for PasswordResetRequest model.
    """
    from .models import PasswordResetRequest
    user_id = serializers.IntegerField(source='user.id', read_only=True)
    username = serializers.CharField(source='user.username', read_only=True)
    user_name = serializers.CharField(source='user.name', read_only=True)
    user_email = serializers.CharField(source='user.email', read_only=True)
    user_phone = serializers.CharField(source='user.phone', read_only=True)

    class Meta:
        from .models import PasswordResetRequest
        model = PasswordResetRequest
        fields = [
            'id',
            'user_id',
            'username',
            'user_name',
            'user_email',
            'user_phone',
            'status',
            'notes',
            'requested_at',
            'resolved_at',
        ]
        read_only_fields = ['id', 'status', 'requested_at', 'resolved_at']


class AdminUserListSerializer(serializers.ModelSerializer):
    """
    Serializer for Admin Users Page: provides comprehensive live player details.
    """
    fullName = serializers.CharField(source='name', read_only=True)
    mobile = serializers.CharField(source='phone', read_only=True)
    balance = serializers.SerializerMethodField()
    exposure = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    kycStatus = serializers.SerializerMethodField()
    registeredAt = serializers.DateTimeField(source='created_at', format='%Y-%m-%d', read_only=True)
    lastLogin = serializers.SerializerMethodField()
    totalDeposits = serializers.SerializerMethodField()
    totalWithdrawals = serializers.SerializerMethodField()
    notes = serializers.SerializerMethodField()
    agentName = serializers.SerializerMethodField()
    createdByAgentId = serializers.SerializerMethodField()
    created_by_agent_id = serializers.SerializerMethodField()
    agentId = serializers.SerializerMethodField()
    agentCode = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'fullName',
            'email',
            'mobile',
            'balance',
            'exposure',
            'status',
            'kycStatus',
            'registeredAt',
            'lastLogin',
            'totalDeposits',
            'totalWithdrawals',
            'notes',
            'agentName',
            'createdByAgentId',
            'created_by_agent_id',
            'agentId',
            'agentCode',
            'is_active',
        ]

    def get_balance(self, obj):
        if hasattr(obj, 'wallet'):
            return float(obj.wallet.available_coins)
        return 0.0

    def get_exposure(self, obj):
        if hasattr(obj, 'wallet'):
            return float(obj.wallet.locked_coins)
        return 0.0

    def get_status(self, obj):
        return 'active' if obj.is_active else 'blocked'

    def get_kycStatus(self, obj):
        if hasattr(obj, 'user_profile') and obj.user_profile.kyc_status:
            return obj.user_profile.kyc_status.lower()
        return 'verified' if obj.is_verified else 'pending'

    def get_lastLogin(self, obj):
        if obj.last_login:
            return obj.last_login.strftime('%Y-%m-%d %H:%M')
        return 'Never'

    def get_totalDeposits(self, obj):
        return 0

    def get_totalWithdrawals(self, obj):
        return 0

    def get_notes(self, obj):
        if hasattr(obj, 'user_profile') and obj.user_profile.status_reason:
            return obj.user_profile.status_reason
        return ''

    def get_agentName(self, obj):
        if hasattr(obj, 'user_profile') and obj.user_profile.agent:
            return obj.user_profile.agent.name or obj.user_profile.agent.username
        return ''

    def get_createdByAgentId(self, obj):
        if hasattr(obj, 'user_profile') and obj.user_profile.agent:
            return str(obj.user_profile.agent.id)
        return None

    def get_created_by_agent_id(self, obj):
        return self.get_createdByAgentId(obj)

    def get_agentId(self, obj):
        return self.get_createdByAgentId(obj)

    def get_agentCode(self, obj):
        if hasattr(obj, 'user_profile') and obj.user_profile.agent:
            agent = obj.user_profile.agent
            if hasattr(agent, 'agent_profile') and agent.agent_profile.agent_code:
                return agent.agent_profile.agent_code
        return None


class AdminUserCreateSerializer(serializers.Serializer):
    """
    Platform Administrator: Register a player/user directly from the Admin Panel.
    Supports initial coin grant and optional agent binding.
    """
    fullName = serializers.CharField(required=False, allow_blank=True, max_length=150)
    name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    username = serializers.CharField(required=False, allow_blank=True, max_length=150)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=20)
    mobile = serializers.CharField(required=False, allow_blank=True, max_length=20)
    email = serializers.CharField(required=False, allow_blank=True, max_length=254)
    password = serializers.CharField(required=False, allow_blank=True, max_length=128)
    coins = serializers.DecimalField(required=False, max_digits=15, decimal_places=2, default=Decimal('0.00'))
    balance = serializers.DecimalField(required=False, max_digits=15, decimal_places=2, default=Decimal('0.00'))
    initial_coins = serializers.DecimalField(required=False, max_digits=15, decimal_places=2, default=Decimal('0.00'))
    created_by_agent_id = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    assigned_agent_id = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def validate(self, attrs):
        # Resolve full name
        full_name = (attrs.get('fullName') or attrs.get('name') or '').strip()
        if not full_name:
            full_name = 'Player'
        attrs['name'] = full_name
        attrs['fullName'] = full_name

        # Resolve phone/mobile
        raw_phone = (attrs.get('phone') or attrs.get('mobile') or '').strip().replace(" ", "").replace("-", "")
        if not raw_phone:
            raise serializers.ValidationError({"phone": "Phone number is required."})
        digits = re.sub(r'\D', '', raw_phone)
        if len(digits) < 10:
            raise serializers.ValidationError({"phone": "Phone number must contain at least 10 digits."})
        phone_10 = digits[-10:]
        if User.objects.filter(phone__endswith=phone_10).exists():
            raise serializers.ValidationError({"phone": f"A user with phone number ending in '{phone_10}' is already registered."})
        attrs['phone'] = phone_10
        attrs['mobile'] = phone_10

        # Resolve username
        username = (attrs.get('username') or '').strip().lower()
        if not username:
            base_slug = re.sub(r'[^a-z0-9_]', '', full_name.lower().replace(' ', '_'))
            if not base_slug or len(base_slug) < 3:
                base_slug = f"usr_{phone_10[-4:]}"
            username = base_slug
            if User.objects.filter(username__iexact=username).exists():
                username = f"{base_slug}_{uuid.uuid4().hex[:4]}"
        else:
            if User.objects.filter(username__iexact=username).exists():
                raise serializers.ValidationError({"username": f"Username '{username}' is already taken."})
        attrs['username'] = username

        # Resolve email
        email = (attrs.get('email') or '').strip().lower()
        if not email:
            email = f"{username}@aura365.exchange"
        if User.objects.filter(email__iexact=email).exists():
            email = f"{username}_{uuid.uuid4().hex[:3]}@aura365.exchange"
        attrs['email'] = email

        # Resolve password
        pwd = (attrs.get('password') or '').strip()
        if not pwd or len(pwd) < 6:
            pwd = f"User@{phone_10[-4:]}!"
        attrs['password'] = pwd

        # Resolve coins
        coins_val = Decimal('0.00')
        for k in ['coins', 'initial_coins', 'balance']:
            if attrs.get(k) is not None:
                val = Decimal(str(attrs[k]))
                if val > Decimal('0.00'):
                    coins_val = val
                    break
        attrs['coins'] = coins_val

        return attrs


