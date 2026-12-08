"""
Authentication, Registration, Profile, and Password Management Views.
"""
from django.contrib.auth import get_user_model
from django.db import models, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.pagination import PageNumberPagination
from rest_framework_simplejwt.views import TokenRefreshView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from apps.wallets.services import WalletService
from apps.wallets.models import WalletTransaction

from .models import UserProfile, PasswordResetRequest
from .permissions import (
    IsAdminRole,
    IsAgentRole,
    IsUserRole,
    IsAgentOrAdmin,
    CanAgentManageUser,
    CanAdminManageAgent,
    IsAgent,
    IsEndUser,
    MustChangePasswordGate,
)
from .serializers import (
    UserRegistrationByAgentSerializer,
    AgentRegistrationByAdminSerializer,
    UserLoginSerializer,
    AgentLoginSerializer,
    AdminLoginSerializer,
    CasinoManagerLoginSerializer,
    LogoutSerializer,
    UserProfileResponseSerializer,
    UserProfileUpdateSerializer,
    SelfPasswordChangeSerializer,
    ManagedPasswordResetSerializer,
    UserChangePasswordSerializer,
    UserForgotPasswordSerializer,
    PasswordResetRequestSerializer,
    AdminUserListSerializer,
    AdminUserCreateSerializer,
)
from .utils import generate_temporary_password

User = get_user_model()


# Helper function to construct uniform JSON responses
def standard_response(success=True, message="", data=None, errors=None, status_code=status.HTTP_200_OK):
    payload = {
        "success": success,
        "message": message,
    }
    if data is not None:
        payload["data"] = data
    if errors is not None:
        payload["errors"] = errors
    return Response(payload, status=status_code)


# ============================================================================
# 1. Registration Views (Agent-Controlled User & Admin-Controlled Agent)
# ============================================================================

class UserRegistrationByAgentView(APIView):
    """
    1. User Registration (Agent-controlled)
    Restricted to authenticated Agents (or Admins).
    Automatically binds the newly registered user under the agent's agency.
    """
    permission_classes = [IsAgentOrAdmin]

    def post(self, request):
        serializer = UserRegistrationByAgentSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            user = serializer.save()
            profile_data = UserProfileResponseSerializer(user).data
            return standard_response(
                success=True,
                message=f"User '{user.username}' successfully registered under agent '{request.user.username}'.",
                data=profile_data,
                status_code=status.HTTP_201_CREATED
            )
        return standard_response(
            success=False,
            message="User registration failed. Please review errors.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class AgentRegistrationByAdminView(APIView):
    """
    2. Agent Registration (Admin-controlled)
    Restricted exclusively to Platform Administrators.
    Provisions a new agent account with commission settings and a unique agent code.
    """
    permission_classes = [IsAdminRole]

    def post(self, request):
        serializer = AgentRegistrationByAdminSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            agent_user = serializer.save()
            profile_data = UserProfileResponseSerializer(agent_user).data
            return standard_response(
                success=True,
                message=f"Agent '{agent_user.username}' successfully registered by administrator.",
                data=profile_data,
                status_code=status.HTTP_201_CREATED
            )
        return standard_response(
            success=False,
            message="Agent registration failed. Please review errors.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


# ============================================================================
# 2. Login Views (User, Agent, Admin)
# ============================================================================

class UserLoginView(APIView):
    """
    3. User Login
    Authenticates regular players/users (role=USER).
    Returns JWT access & refresh tokens along with must_change_password security flag.
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        serializer = UserLoginSerializer(data=request.data)
        if serializer.is_valid():
            result = serializer.validated_data
            user = result['user']

            if not user.is_active:
                return standard_response(
                    success=False,
                    message="Your account has been deactivated. Please contact your managing agent.",
                    status_code=status.HTTP_403_FORBIDDEN
                )

            profile_data = UserProfileResponseSerializer(user).data
            wallet_data = {
                "total_balance": str(user.wallet.total_balance) if hasattr(user, 'wallet') else "0.00",
                "available_coins": str(user.wallet.available_coins) if hasattr(user, 'wallet') else "0.00",
                "locked_coins": str(user.wallet.locked_coins) if hasattr(user, 'wallet') else "0.00",
                "is_locked": user.wallet.is_locked if hasattr(user, 'wallet') else False,
            }
            response_payload = {
                "success": True,
                "message": "User login successful.",
                "must_change_password": user.must_change_password,
                "access_token": result['access_token'],
                "refresh_token": result['refresh_token'],
                "user": profile_data,
                "wallet": wallet_data,
                "data": {
                    "tokens": {
                        "access": result['access_token'],
                        "refresh": result['refresh_token'],
                        "token_type": "Bearer",
                    },
                    "must_change_password": user.must_change_password,
                    "access_token": result['access_token'],
                    "refresh_token": result['refresh_token'],
                    "user": profile_data,
                    "wallet": wallet_data,
                }
            }
            return Response(response_payload, status=status.HTTP_200_OK)
        return standard_response(
            success=False,
            message="Login failed.",
            errors=serializer.errors,
            status_code=status.HTTP_401_UNAUTHORIZED
        )


class SeamlessUserTokenView(APIView):
    """
    Upgrades an already-authenticated player session to a real SimpleJWT token.

    Tokens are only ever minted for the authenticated account itself: anonymous
    requests, other roles, inactive accounts and accounts awaiting a password
    change are rejected.
    """
    permission_classes = [IsAuthenticated, IsUserRole, MustChangePasswordGate]

    def post(self, request):
        user = request.user

        if not user.is_active:
            return standard_response(
                success=False,
                message="Your account has been deactivated. Please contact your managing agent.",
                status_code=status.HTTP_403_FORBIDDEN
            )

        # An identifier may be supplied for client convenience, but it must
        # resolve to the authenticated user - never to a different account.
        identifier = (
            request.data.get('username')
            or request.data.get('identifier')
            or request.data.get('phone')
            or request.data.get('user_id')
        )
        if identifier is not None:
            identifier = str(identifier).strip().lower()
            own_identifiers = {
                str(user.username).strip().lower(),
                str(user.phone).strip().lower(),
                str(user.id),
            }
            if identifier not in own_identifiers:
                return standard_response(
                    success=False,
                    message="You can only request a token for your own account.",
                    status_code=status.HTTP_403_FORBIDDEN
                )

        from rest_framework_simplejwt.tokens import RefreshToken
        refresh = RefreshToken.for_user(user)
        access_token = str(refresh.access_token)
        refresh_token = str(refresh)

        return standard_response(
            success=True,
            message="Session token issued successfully.",
            data={
                "access_token": access_token,
                "refresh_token": refresh_token,
                "user_id": user.id,
                "username": user.username,
            },
            status_code=status.HTTP_200_OK
        )


class AgentLoginView(APIView):
    """
    4. Agent Login
    Authenticates agents (role=AGENT).
    Returns JWT access & refresh tokens with agent commission metrics.
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        serializer = AgentLoginSerializer(data=request.data)
        if serializer.is_valid():
            result = serializer.validated_data
            user = result['user']
            profile_data = UserProfileResponseSerializer(user).data
            return standard_response(
                success=True,
                message="Agent login successful.",
                data={
                    "tokens": {
                        "access": result['access_token'],
                        "refresh": result['refresh_token'],
                        "token_type": "Bearer",
                    },
                    "agent": profile_data
                },
                status_code=status.HTTP_200_OK
            )
        return standard_response(
            success=False,
            message="Agent login failed.",
            errors=serializer.errors,
            status_code=status.HTTP_401_UNAUTHORIZED
        )


class AdminLoginView(APIView):
    """
    5. Admin Login
    Authenticates administrators (role=ADMIN or superuser).
    Returns JWT access & refresh tokens.
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        serializer = AdminLoginSerializer(data=request.data)
        if serializer.is_valid():
            result = serializer.validated_data
            user = result['user']
            profile_data = UserProfileResponseSerializer(user).data
            return standard_response(
                success=True,
                message="Admin login successful.",
                data={
                    "tokens": {
                        "access": result['access_token'],
                        "refresh": result['refresh_token'],
                        "token_type": "Bearer",
                    },
                    "token": result['access_token'],
                    "access_token": result['access_token'],
                    "refresh_token": result['refresh_token'],
                    "admin": profile_data,
                    "user": profile_data
                },
                status_code=status.HTTP_200_OK
            )
        return standard_response(
            success=False,
            message="Admin login failed.",
            errors=serializer.errors,
            status_code=status.HTTP_401_UNAUTHORIZED
        )


class CasinoManagerLoginView(APIView):
    """
    Casino Manager Login (POST /api/casino-manager/login/)
    Authenticates Managers (role=MANAGER) or Admins (role=ADMIN) using email, mobile, or username.
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        serializer = CasinoManagerLoginSerializer(data=request.data)
        if serializer.is_valid():
            result = serializer.validated_data
            user = result['user']
            profile_data = UserProfileResponseSerializer(user).data
            return standard_response(
                success=True,
                message="Casino Manager login successful.",
                data={
                    "tokens": {
                        "access": result['access_token'],
                        "refresh": result['refresh_token'],
                        "token_type": "Bearer",
                    },
                    "token": result['access_token'],
                    "access_token": result['access_token'],
                    "refresh_token": result['refresh_token'],
                    "manager": profile_data,
                    "user": profile_data,
                },
                status_code=status.HTTP_200_OK,
            )
        return standard_response(
            success=False,
            message="Casino Manager login failed.",
            errors=serializer.errors,
            status_code=status.HTTP_401_UNAUTHORIZED,
        )


def _format_manager_dto(user: User) -> dict:
    return {
        "id": str(user.id),
        "fullName": user.name or user.username,
        "mobile": user.phone,
        "email": user.email,
        "status": "active" if user.is_active else "inactive",
        "createdAt": user.created_at.isoformat(),
    }


class AdminManagerListCreateView(APIView):
    """
    GET /api/admin/managers/ -> list all Casino Managers
    POST /api/admin/managers/ -> onboard a new Casino Manager
    """
    permission_classes = [IsAdminRole]

    def get(self, request):
        managers = User.objects.filter(role=User.Role.MANAGER).order_by('-created_at')
        return standard_response(
            success=True,
            message="Managers retrieved successfully.",
            data=[_format_manager_dto(m) for m in managers],
            status_code=status.HTTP_200_OK,
        )

    def post(self, request):
        full_name = str(request.data.get('fullName') or request.data.get('name') or '').strip()
        mobile = str(request.data.get('mobile') or request.data.get('phone') or '').strip()
        email = str(request.data.get('email') or '').strip().lower()
        password = str(request.data.get('password') or '')

        if not full_name or not mobile or not email or not password:
            return standard_response(
                success=False,
                message="fullName, mobile, email, and password are required.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        if User.objects.filter(email__iexact=email).exists():
            return standard_response(
                success=False,
                message="A manager with this email address already exists.",
                errors={"field": "email"},
                status_code=status.HTTP_409_CONFLICT,
            )

        if User.objects.filter(phone=mobile).exists():
            return standard_response(
                success=False,
                message="A manager with this mobile number already exists.",
                errors={"field": "mobile"},
                status_code=status.HTTP_409_CONFLICT,
            )

        base_username = email.split('@')[0] or 'manager'
        username = base_username
        counter = 1
        while User.objects.filter(username__iexact=username).exists():
            username = f"{base_username}{counter}"
            counter += 1

        manager = User.objects.create_user(
            username=username,
            email=email,
            phone=mobile,
            password=password,
            name=full_name,
            role=User.Role.MANAGER,
            is_verified=True,
            is_active=True,
        )

        return standard_response(
            success=True,
            message="Manager onboarded successfully",
            data=_format_manager_dto(manager),
            status_code=status.HTTP_201_CREATED,
        )


class AdminManagerStatusView(APIView):
    """
    PATCH /api/admin/managers/<manager_id>/status/ -> toggle manager active/inactive
    """
    permission_classes = [IsAdminRole]

    def patch(self, request, manager_id: str):
        manager = User.objects.filter(id=manager_id, role=User.Role.MANAGER).first()
        if not manager:
            return standard_response(
                success=False,
                message="Manager not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        next_status = str(request.data.get('status') or '').strip().lower()
        if next_status not in ('active', 'inactive'):
            return standard_response(
                success=False,
                message="Status must be 'active' or 'inactive'.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        manager.is_active = next_status == 'active'
        manager.save(update_fields=['is_active'])

        return standard_response(
            success=True,
            message=f"Manager marked as {next_status}",
            data=_format_manager_dto(manager),
            status_code=status.HTTP_200_OK,
        )


# ============================================================================
# 3. JWT Refresh Token View
# ============================================================================

class CustomTokenRefreshView(TokenRefreshView):
    """
    6 & 7. Refresh expired JWT access token using a valid refresh token.
    Wraps standard SimpleJWT response into uniform JSON structure.
    """
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        try:
            serializer.is_valid(raise_exception=True)
        except TokenError as e:
            raise InvalidToken(e.args[0])
        except Exception as e:
            return standard_response(
                success=False,
                message="Token refresh failed.",
                errors={"refresh": str(e)},
                status_code=status.HTTP_400_BAD_REQUEST
            )

        return standard_response(
            success=True,
            message="Access token refreshed successfully.",
            data=serializer.validated_data,
            status_code=status.HTTP_200_OK
        )


# ============================================================================
# 4. Logout View (Token Blacklisting)
# ============================================================================

class LogoutView(APIView):
    """
    8. Logout API
    Blacklists the supplied refresh token so it cannot be used again.
    Requires authentication.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        if serializer.is_valid():
            return standard_response(
                success=True,
                message="Successfully logged out. Refresh token has been revoked.",
                status_code=status.HTTP_200_OK
            )
        return standard_response(
            success=False,
            message="Logout failed.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


# ============================================================================
# 5. Profile Management (Get Profile & Update Profile)
# ============================================================================

class UserProfileView(APIView):
    """
    9. Get Profile (GET)
    10. Update Profile (PUT / PATCH)
    Strictly restricted to the authenticated user's own profile.
    Blocked if must_change_password=True.
    """
    permission_classes = [IsAuthenticated, MustChangePasswordGate]

    def handle_exception(self, exc):
        """Keep the plain ``detail`` shape expected by clients for the password gate."""
        user = getattr(self.request, 'user', None)
        if (
            isinstance(exc, exceptions.PermissionDenied)
            and user is not None
            and getattr(user, 'must_change_password', False)
        ):
            detail = str(getattr(exc, 'detail', '') or MustChangePasswordGate.message)
            return Response({"detail": detail}, status=status.HTTP_403_FORBIDDEN)
        return super().handle_exception(exc)

    def get(self, request):
        serializer = UserProfileResponseSerializer(request.user)
        return standard_response(
            success=True,
            message="Profile fetched successfully.",
            data=serializer.data,
            status_code=status.HTTP_200_OK
        )

    def patch(self, request):
        serializer = UserProfileUpdateSerializer(
            instance=request.user,
            data=request.data,
            partial=True,
            context={'request': request}
        )
        if serializer.is_valid():
            serializer.save()
            updated_profile = UserProfileResponseSerializer(request.user).data
            return standard_response(
                success=True,
                message="Profile updated successfully.",
                data=updated_profile,
                status_code=status.HTTP_200_OK
            )
        return standard_response(
            success=False,
            message="Profile update failed.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )

    def put(self, request):
        return self.patch(request)


# ============================================================================
# 6. Password Changing & Reset APIs
# ============================================================================

class SelfPasswordChangeView(APIView):
    """
    Self Password Change
    Allows any authenticated user/agent/admin to change their own password.
    Requires old_password, new_password, confirm_new_password.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = SelfPasswordChangeSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return standard_response(
                success=True,
                message="Your password has been changed successfully.",
                status_code=status.HTTP_200_OK
            )
        return standard_response(
            success=False,
            message="Password change failed.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class AgentChangeUserPasswordView(APIView):
    """
    Agent changes password for a User:
    Restricted to the Agent managing the user (or Admin).
    """
    permission_classes = [CanAgentManageUser]

    def post(self, request, user_id):
        target_user = get_object_or_404(User, id=user_id, role=User.Role.USER)
        self.check_object_permissions(request, target_user)

        serializer = ManagedPasswordResetSerializer(data=request.data)
        if serializer.is_valid():
            new_password = serializer.validated_data['new_password']
            target_user.set_password(new_password)
            target_user.save()
            return standard_response(
                success=True,
                message=f"Password for user '{target_user.username}' (ID: {target_user.id}) successfully updated by agent.",
                status_code=status.HTTP_200_OK
            )
        return standard_response(
            success=False,
            message="Failed to change user password.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class AdminChangeAgentPasswordView(APIView):
    """
    Admin changes password for an Agent:
    Restricted exclusively to Platform Administrators.
    """
    permission_classes = [CanAdminManageAgent]

    def post(self, request, agent_id):
        target_agent = get_object_or_404(User, id=agent_id, role=User.Role.AGENT)
        self.check_object_permissions(request, target_agent)

        serializer = ManagedPasswordResetSerializer(data=request.data)
        if serializer.is_valid():
            new_password = serializer.validated_data['new_password']
            target_agent.set_password(new_password)
            target_agent.save()
            return standard_response(
                success=True,
                message=f"Password for agent '{target_agent.username}' (ID: {target_agent.id}) successfully updated by admin.",
                status_code=status.HTTP_200_OK
            )
        return standard_response(
            success=False,
            message="Failed to change agent password.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class AgentManagedUsersListView(APIView):
    """
    Bonus endpoint: Allows an Agent to view all players registered under their agency.
    """
    permission_classes = [IsAgentRole]

    def get(self, request):
        users = User.objects.filter(
            role=User.Role.USER,
            user_profile__agent=request.user
        ).select_related('user_profile', 'wallet')
        serializer = UserProfileResponseSerializer(users, many=True)
        return standard_response(
            success=True,
            message="Retrieved downline users.",
            data={"count": users.count(), "users": serializer.data},
            status_code=status.HTTP_200_OK
        )


# ============================================================================
# 8. User Password Change & Forgot-Password Views
# ============================================================================

class UserChangePasswordView(APIView):
    """
    POST /api/user/change-password/
    Allows an authenticated user to change their password (required when must_change_password=True).
    Requires old/temp password + new password + confirm password.
    Sets must_change_password=False and is_first_login=False upon success.
    """
    permission_classes = [IsAuthenticated, IsEndUser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'change_password'

    def post(self, request):
        serializer = UserChangePasswordSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            new_password = serializer.validated_data['new_password']
            user = request.user
            user.set_password(new_password)
            user.must_change_password = False
            user.is_first_login = False
            user.save(update_fields=['password', 'must_change_password', 'is_first_login', 'updated_at'])
            return standard_response(
                success=True,
                message="Password successfully changed. You can now use your new password.",
                data={
                    "user_id": user.id,
                    "username": user.username,
                    "must_change_password": False,
                },
                status_code=status.HTTP_200_OK
            )
        return standard_response(
            success=False,
            message="Failed to change password. Please verify the credentials provided.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class AdminChangePasswordView(APIView):
    """
    POST /api/admin/change-password/
    Allows an authenticated Admin to change their own password.
    Requires old_password (or current_password) + new_password (and optional confirm_password).
    """
    permission_classes = [IsAuthenticated, IsAdminRole]

    def post(self, request):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError

        old_password = request.data.get('old_password') or request.data.get('current_password') or ''
        new_password = request.data.get('new_password') or ''
        confirm_password = request.data.get('confirm_password')

        if not old_password:
            return standard_response(
                success=False,
                message="Current password is required.",
                errors={"old_password": ["Current password is required."]},
                status_code=status.HTTP_400_BAD_REQUEST
            )

        if not request.user.check_password(old_password):
            return standard_response(
                success=False,
                message="Current password is incorrect.",
                errors={"old_password": ["Current password is incorrect."]},
                status_code=status.HTTP_400_BAD_REQUEST
            )

        if not new_password or len(new_password) < 6:
            return standard_response(
                success=False,
                message="New password must be at least 6 characters.",
                errors={"new_password": ["New password must be at least 6 characters."]},
                status_code=status.HTTP_400_BAD_REQUEST
            )

        if confirm_password is not None and new_password != confirm_password:
            return standard_response(
                success=False,
                message="New password and confirmation password do not match.",
                errors={"confirm_password": ["Passwords do not match."]},
                status_code=status.HTTP_400_BAD_REQUEST
            )

        try:
            validate_password(new_password, user=request.user)
        except DjangoValidationError as exc:
            return standard_response(
                success=False,
                message=exc.messages[0] if exc.messages else "Password does not meet security requirements.",
                errors={"new_password": list(exc.messages)},
                status_code=status.HTTP_400_BAD_REQUEST
            )

        user = request.user
        user.set_password(new_password)
        user.must_change_password = False
        user.is_first_login = False
        user.save(update_fields=['password', 'must_change_password', 'is_first_login', 'updated_at'])

        return standard_response(
            success=True,
            message="Admin password updated successfully.",
            data={"admin_id": user.id, "username": user.username},
            status_code=status.HTTP_200_OK
        )


class UserForgotPasswordView(APIView):
    """
    POST /api/user/forgot-password/
    Public, throttled endpoint for end-users to submit a password reset request.
    Creates a pending PasswordResetRequest and notifies the user's managing agent.
    Always returns the exact same generic success message to prevent user enumeration.
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'forgot_password'

    def post(self, request):
        from django.db import models
        from apps.notifications.models import Notification
        from apps.notifications.services import NotificationService

        serializer = UserForgotPasswordSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Please provide a valid username or email address.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        identifier = serializer.validated_data['resolved_identifier']
        user = User.objects.filter(
            models.Q(username__iexact=identifier) |
            models.Q(email__iexact=identifier) |
            models.Q(phone=identifier),
            role=User.Role.USER
        ).select_related('user_profile__agent').first()

        if user and hasattr(user, 'user_profile') and user.user_profile.agent:
            agent = user.user_profile.agent
            reset_req, _ = PasswordResetRequest.objects.get_or_create(
                user=user,
                agent=agent,
                status=PasswordResetRequest.Status.PENDING,
                defaults={'notes': f'Forgot-password request submitted by user {user.username}.'}
            )

            # Create Notification for Agent
            notif = Notification.objects.create(
                user=agent,
                event_type=Notification.EventType.PASSWORD_RESET_REQUEST,
                category=Notification.Category.ACCOUNT,
                title="Player Password Reset Request",
                message=f"Player '{user.name or user.username}' ({user.username}) has requested a password reset.",
                data={
                    "reference_id": str(reset_req.id),
                    "request_id": reset_req.id,
                    "user_id": user.id,
                    "username": user.username,
                    "email": user.email,
                }
            )

            # Realtime push via Django Channels to WebSocket group agent_<agent_id>
            try:
                NotificationService.send_realtime_push(agent, notif)
            except Exception:
                pass

        return standard_response(
            success=True,
            message="If an account matching the provided identifier exists, a reset request has been forwarded to your managing agent.",
            data={"status": "pending"},
            status_code=status.HTTP_200_OK
        )


# ============================================================================
# 9. Agent Password Reset Requests Management Views
# ============================================================================

class AgentPasswordResetRequestListView(APIView):
    """
    GET /api/agent/password-requests/
    Allows an authenticated Agent to view downline password reset requests.
    Supports ?status=pending (or other statuses) and pagination.
    """
    permission_classes = [IsAuthenticated, IsAgent]

    def get(self, request):
        queryset = PasswordResetRequest.objects.filter(agent=request.user).select_related('user').order_by('-requested_at')
        status_param = request.query_params.get('status')
        if status_param:
            queryset = queryset.filter(status__iexact=status_param.strip())

        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(queryset, request)
        serializer = PasswordResetRequestSerializer(page, many=True)

        return standard_response(
            success=True,
            message="Password reset requests retrieved.",
            data={
                "count": paginator.page.paginator.count,
                "total_pages": paginator.page.paginator.num_pages,
                "current_page": paginator.page.number,
                "results": serializer.data
            },
            status_code=status.HTTP_200_OK
        )


class AgentPasswordResetApproveView(APIView):
    """
    POST /api/agent/password-requests/<id>/reset/
    The agent opens a request and clicks "Generate new password".
    The system generates a new temporary password, returns it to the agent ONCE,
    sets must_change_password=True, and marks the request as completed.
    """
    permission_classes = [IsAuthenticated, IsAgent]

    def post(self, request, request_id):
        reset_req = get_object_or_404(
            PasswordResetRequest.objects.select_related('user'),
            id=request_id,
            agent=request.user
        )

        target_user = reset_req.user
        custom_pwd = (request.data.get('new_password') or request.data.get('password') or '').strip()
        if custom_pwd:
            if len(custom_pwd) < 8 or not any(c.isdigit() for c in custom_pwd) or not any(c.isalpha() for c in custom_pwd):
                return standard_response(
                    success=False,
                    message="Password must be at least 8 characters and contain at least one letter and one number.",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
            temp_password = custom_pwd
        else:
            temp_password = generate_temporary_password()

        # Update target user password and require change on next login
        target_user.set_password(temp_password)
        target_user.must_change_password = True
        target_user.is_first_login = True
        target_user.save(update_fields=['password', 'must_change_password', 'is_first_login', 'updated_at'])

        # Mark request completed
        reset_req.status = PasswordResetRequest.Status.COMPLETED
        reset_req.resolved_at = timezone.now()
        reset_req.save(update_fields=['status', 'resolved_at'])

        return standard_response(
            success=True,
            message=f"Temporary password generated for '{target_user.username}'. Please share this password with the user.",
            data={
                "request_id": reset_req.id,
                "user_id": target_user.id,
                "username": target_user.username,
                "temporary_password": temp_password,
                "must_change_password": True,
                "status": reset_req.status,
                "resolved_at": reset_req.resolved_at,
            },
            status_code=status.HTTP_200_OK
        )


class AgentPasswordResetRejectView(APIView):
    """
    POST /api/agent/password-requests/<id>/reject/
    Allows an agent to reject a downline password reset request.
    """
    permission_classes = [IsAuthenticated, IsAgent]

    def post(self, request, request_id):
        reset_req = get_object_or_404(
            PasswordResetRequest.objects.select_related('user'),
            id=request_id,
            agent=request.user
        )
        reset_req.status = PasswordResetRequest.Status.REJECTED
        reset_req.resolved_at = timezone.now()
        reset_req.notes = request.data.get('reason', 'Rejected by agent.')
        reset_req.save(update_fields=['status', 'resolved_at', 'notes'])

        return standard_response(
            success=True,
            message="Password reset request rejected.",
            data={"request_id": reset_req.id, "status": reset_req.status},
            status_code=status.HTTP_200_OK
        )


class AdminUserListView(APIView):
    """
    Platform Administrator: View and search all real players (role=USER).
    Supports search by username, name, phone, email and status filtering.
    """
    permission_classes = [IsAdminRole]

    def get(self, request):
        queryset = User.objects.filter(role=User.Role.USER).select_related('user_profile', 'user_profile__agent', 'wallet')

        is_active_param = request.query_params.get('is_active')
        if is_active_param is not None:
            is_active_val = is_active_param.lower() in ('true', '1', 't', 'active')
            queryset = queryset.filter(is_active=is_active_val)

        status_param = request.query_params.get('status')
        if status_param:
            if status_param.lower() == 'active':
                queryset = queryset.filter(is_active=True)
            elif status_param.lower() in ('blocked', 'suspended', 'inactive'):
                queryset = queryset.filter(is_active=False)

        search = request.query_params.get('search')
        if search:
            search = search.strip()
            queryset = queryset.filter(
                models.Q(username__icontains=search) |
                models.Q(name__icontains=search) |
                models.Q(email__icontains=search) |
                models.Q(phone__icontains=search)
            )

        queryset = queryset.order_by('-created_at')

        paginator = PageNumberPagination()
        paginator.page_size = 50
        page = paginator.paginate_queryset(queryset, request)
        serializer = AdminUserListSerializer(page, many=True)

        return standard_response(
            success=True,
            message="Users retrieved successfully.",
            data={
                "count": paginator.page.paginator.count,
                "total_pages": paginator.page.paginator.num_pages,
                "current_page": paginator.page.number,
                "results": serializer.data
            },
            status_code=status.HTTP_200_OK
        )

    def post(self, request):
        return AdminUserCreateView().post(request)


class AdminUserCreateView(APIView):
    """
    Platform Administrator: Register a player directly from Admin Panel.
    API: POST /api/admin/users/
         POST /api/admin/users/create/
    Returns user details and plaintext credentials for admin confirmation/copy.
    """
    permission_classes = [IsAdminRole]

    @transaction.atomic
    def post(self, request):
        serializer = AdminUserCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="User registration validation failed.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        data = serializer.validated_data

        user = User.objects.create_user(
            username=data['username'],
            email=data['email'],
            phone=data['phone'],
            name=data['name'],
            password=data['password'],
            role=User.Role.USER
        )
        user.is_active = True
        user.is_verified = True
        user.save(update_fields=['is_active', 'is_verified'])

        # Managing agent binding
        agent_id_raw = data.get('created_by_agent_id') or data.get('assigned_agent_id')
        agent_user = None
        if agent_id_raw:
            clean_agent_str = str(agent_id_raw).strip()
            if clean_agent_str.isdigit():
                agent_user = User.objects.filter(role=User.Role.AGENT, id=int(clean_agent_str)).first()
            if not agent_user:
                agent_user = User.objects.filter(role=User.Role.AGENT, agent_profile__agent_code__iexact=clean_agent_str).first()
            if not agent_user:
                agent_user = User.objects.filter(role=User.Role.AGENT, username__iexact=clean_agent_str).first()

        profile, _ = UserProfile.objects.get_or_create(user=user)
        if agent_user:
            profile.agent = agent_user
            profile.save(update_fields=['agent'])

        # Initial Coins Grant
        coins_amount = data.get('coins')
        if coins_amount and coins_amount > 0:
            WalletService.credit_coins(
                user=user,
                amount=coins_amount,
                category=WalletTransaction.Category.DEPOSIT,
                description="Welcome bonus / Initial deposit granted by Admin",
                reference_id=f"ADM-GRANT-{user.id}",
                performed_by=request.user
            )

        user.refresh_from_db()
        response_data = AdminUserListSerializer(user).data
        response_data['temporary_password'] = data['password']
        response_data['password'] = data['password']

        return standard_response(
            success=True,
            message=f"User '{user.username}' successfully registered by administrator.",
            data=response_data,
            status_code=status.HTTP_201_CREATED
        )


class AdminUserToggleStatusView(APIView):
    """
    Platform Administrator: Block or unblock a player account.
    """
    permission_classes = [IsAdminRole]

    def patch(self, request, user_id):
        user = get_object_or_404(User, id=user_id, role=User.Role.USER)

        requested_status = request.data.get('status')
        reason = request.data.get('reason') or request.data.get('note', '')

        if requested_status is not None:
            if isinstance(requested_status, str):
                user.is_active = requested_status.lower() == 'active'
            elif isinstance(requested_status, bool):
                user.is_active = requested_status
        elif 'is_active' in request.data:
            user.is_active = bool(request.data.get('is_active'))
        else:
            user.is_active = not user.is_active

        user.save(update_fields=['is_active'])

        if hasattr(user, 'user_profile'):
            user.user_profile.status_reason = reason
            user.user_profile.status_updated_at = timezone.now()
            user.user_profile.save(update_fields=['status_reason', 'status_updated_at'])

        status_text = 'active' if user.is_active else 'blocked'
        return standard_response(
            success=True,
            message=f"User '{user.username}' status updated to {status_text}.",
            data={
                "id": str(user.id),
                "username": user.username,
                "is_active": user.is_active,
                "status": status_text,
                "notes": reason,
            },
            status_code=status.HTTP_200_OK
        )

    def post(self, request, user_id):
        return self.patch(request, user_id)


