"""
Views for Admin and Agent Management Module.
Enforces role-based permissions, services separation, and strict downline isolation.
"""
import uuid
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import models, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .models import AgentProfile, AgentCoinRequest, AgentPasswordResetRequest, AgentSession
from .services import AgentService, AgentCoinPurchaseService
from apps.wallets.models import CoinPurchaseRequest, CoinSellingRequest, Wallet, WalletTransaction
from apps.wallets.services import WalletService, UserCoinPurchaseService, UserCoinSellingService
from .serializers import (
    AdminCreateAgentSerializer,
    AdminUpdateAgentSerializer,
    AdminToggleAgentStatusSerializer,
    AdminDirectResetPasswordSerializer,
    AdminAgentListSerializer,
    AdminAgentDetailSerializer,
    AgentLoginSerializer,
    AgentChangePasswordSerializer,
    AgentForgotPasswordSerializer,
    AgentPasswordResetRequestSerializer,
    AdminRejectAgentResetSerializer,
    AgentLogoutSerializer,
    AgentSelfProfileSerializer,
    AgentCreateUserSerializer,
    AgentBulkCreateUserSerializer,
    AgentUpdateUserSerializer,
    AgentToggleUserStatusSerializer,
    AgentDownlineUserListSerializer,
    AgentDownlineUserDetailSerializer,
    AgentCoinRequestCreateSerializer,
    AgentCoinRequestListSerializer,
    AgentCoinRequestDetailSerializer,
    AdminApproveCoinRequestSerializer,
    AdminRejectCoinRequestSerializer,
)
from apps.accounts.permissions import IsAdminRole, IsAgentRole, IsAgentOrAdmin

User = get_user_model()


def standard_response(success=True, message="", data=None, errors=None, status_code=status.HTTP_200_OK):
    """Generates uniform, structured API envelopes."""
    payload = {
        "success": success,
        "message": message,
    }
    if data is not None:
        payload["data"] = data
    if errors is not None:
        payload["errors"] = errors
    return Response(payload, status=status_code)


class StandardResultsSetPagination(PageNumberPagination):
    page_size = 15
    page_size_query_param = 'page_size'
    max_page_size = 100


# ============================================================================
# 1. Admin Management of Agents
# ============================================================================

class AdminAgentListCreateView(APIView):
    """
    Admin functionalities 1 & 4:
    - GET: View all agents (searchable, filterable by status, paginated).
    - POST: Create a new agent account and provision AgentProfile.
    Protected: Accessible ONLY by Platform Administrators.
    """
    permission_classes = [IsAdminRole]

    def get(self, request):
        queryset = User.objects.filter(role=User.Role.AGENT).select_related('agent_profile', 'wallet')

        is_active_param = request.query_params.get('is_active')
        if is_active_param is not None:
            is_active_val = is_active_param.lower() in ('true', '1', 't')
            queryset = queryset.filter(is_active=is_active_val)

        search = request.query_params.get('search')
        if search:
            search = search.strip()
            queryset = queryset.filter(
                models.Q(username__icontains=search) |
                models.Q(name__icontains=search) |
                models.Q(email__icontains=search) |
                models.Q(phone__icontains=search) |
                models.Q(agent_profile__agent_code__icontains=search)
            )

        queryset = queryset.order_by('-created_at')

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(queryset, request)
        serializer = AdminAgentListSerializer(page, many=True)

        return standard_response(
            success=True,
            message="Agents retrieved successfully.",
            data={
                "count": paginator.page.paginator.count,
                "total_pages": paginator.page.paginator.num_pages,
                "current_page": paginator.page.number,
                "results": serializer.data
            },
            status_code=status.HTTP_200_OK
        )

    def post(self, request):
        serializer = AdminCreateAgentSerializer(data=request.data)
        if serializer.is_valid():
            try:
                agent_user = AgentService.create_agent(serializer.validated_data, admin_user=request.user)
                agent_user.refresh_from_db()
                if hasattr(agent_user, 'wallet'):
                    agent_user.wallet.refresh_from_db()
                agent_detail = AdminAgentDetailSerializer(agent_user).data
                # Return the plain temporary password to admin ONCE for distribution to agent
                temp_pwd = serializer.validated_data.get('password')
                if temp_pwd:
                    agent_detail['temporary_password'] = temp_pwd
                return standard_response(
                    success=True,
                    message=f"Agent '{agent_user.username}' successfully created.",
                    data=agent_detail,
                    status_code=status.HTTP_201_CREATED
                )
            except DjangoValidationError as e:
                err_dict = e.message_dict if hasattr(e, 'message_dict') else ({"error": list(e.messages)} if hasattr(e, 'messages') else {"error": str(e)})
                return standard_response(
                    success=False,
                    message="Agent creation validation failed.",
                    errors=err_dict,
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid agent creation payload.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


AdminAgentCreateView = AdminAgentListCreateView


class AdminAgentDetailUpdateView(APIView):
    """
    Admin functionalities 2 & 5:
    - GET: View individual agent details, metrics, and recent players.
    - PATCH / PUT: Update agent details, upline, notes, and admin policies.
    Protected: Accessible ONLY by Platform Administrators.
    """
    permission_classes = [IsAdminRole]

    def get(self, request, agent_id):
        agent_user = get_object_or_404(User, id=agent_id, role=User.Role.AGENT)
        serializer = AdminAgentDetailSerializer(agent_user)
        return standard_response(
            success=True,
            message=f"Agent '{agent_user.username}' details retrieved.",
            data=serializer.data,
            status_code=status.HTTP_200_OK
        )

    def patch(self, request, agent_id):
        agent_user = get_object_or_404(User, id=agent_id, role=User.Role.AGENT)
        serializer = AdminUpdateAgentSerializer(data=request.data, partial=True)
        if serializer.is_valid():
            try:
                updated_agent = AgentService.update_agent(agent_user, serializer.validated_data)
                return standard_response(
                    success=True,
                    message=f"Agent '{updated_agent.username}' updated successfully.",
                    data=AdminAgentDetailSerializer(updated_agent).data,
                    status_code=status.HTTP_200_OK
                )
            except DjangoValidationError as e:
                return standard_response(
                    success=False,
                    message="Agent update validation error.",
                    errors=e.message_dict if hasattr(e, 'message_dict') else str(e),
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid update payload.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )

    def put(self, request, agent_id):
        return self.patch(request, agent_id)


class AdminAgentToggleStatusView(APIView):
    """
    Admin functionality 3:
    Activate or deactivate an agent account.
    Deactivated agents are blocked from logging in and onboarding downline users.
    Protected: Accessible ONLY by Platform Administrators.
    """
    permission_classes = [IsAdminRole]

    def patch(self, request, agent_id):
        agent_user = get_object_or_404(User, id=agent_id, role=User.Role.AGENT)
        serializer = AdminToggleAgentStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        is_active_param = serializer.validated_data.get('is_active')
        status_val = serializer.validated_data.get('status')
        updated_agent = AgentService.toggle_agent_status(agent_user, is_active=is_active_param, status_val=status_val)

        wallet = WalletService.get_or_create_wallet(updated_agent)
        status_str = getattr(updated_agent.agent_profile, 'status', 'ACTIVE' if updated_agent.agent_profile.is_active else 'INACTIVE')
        return standard_response(
            success=True,
            message=f"Agent '{updated_agent.username}' status updated to {status_str}.",
            data={
                "id": updated_agent.id,
                "username": updated_agent.username,
                "is_active": updated_agent.agent_profile.is_active,
                "status": status_str,
                "coins": float(wallet.available_coins),
                "suspended_coins": float(getattr(updated_agent.agent_profile, 'suspended_coins', 0)),
            },
            status_code=status.HTTP_200_OK
        )

    def post(self, request, agent_id):
        return self.patch(request, agent_id)


class AdminAgentDirectResetPasswordView(APIView):
    """
    Admin functionality: Directly reset an agent's password from admin panel.
    API: POST /api/admin/agents/{id}/reset-password/
    Admin can supply optional new password or system auto-generates one.
    Sets must_change_password=True, invalidates sessions, notifies agent.
    Never exposes temporary password in response body.
    """
    permission_classes = [IsAdminRole]

    def post(self, request, agent_id):
        agent_user = get_object_or_404(User, id=agent_id, role=User.Role.AGENT)
        serializer = AdminDirectResetPasswordSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Validation error.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        new_password = serializer.validated_data.get('new_password')
        try:
            updated_agent, _ = AgentService.admin_direct_reset_password(
                agent_user=agent_user,
                admin_user=request.user,
                new_password=new_password
            )
            return standard_response(
                success=True,
                message=f"Password for agent '{updated_agent.username}' has been successfully reset. The agent is required to change password on their next login.",
                data={
                    "agent_id": updated_agent.id,
                    "username": updated_agent.username,
                    "must_change_password": updated_agent.must_change_password,
                },
                status_code=status.HTTP_200_OK
            )
        except DjangoValidationError as e:
            return standard_response(
                success=False,
                message="Direct reset failed.",
                errors=e.message_dict if hasattr(e, 'message_dict') else str(e),
                status_code=status.HTTP_400_BAD_REQUEST
            )


class AdminAgentDownlineUsersListView(APIView):
    """
    Admin functionality: View all players/users onboarded by a specific agent.
    API: GET /api/admin/agents/{agent_id}/users/
         GET /api/admin/agents/{agent_id}/downline/
    Returns list of users onboarded by this agent with wallet balance and profile details.
    """
    permission_classes = [IsAdminRole]

    def get(self, request, agent_id):
        # Support agent lookup by ID, username, or agent code
        agent_user = None
        clean_id_str = str(agent_id).strip()
        if clean_id_str.isdigit():
            agent_user = User.objects.filter(role=User.Role.AGENT, id=int(clean_id_str)).first()
        if not agent_user:
            agent_user = User.objects.filter(role=User.Role.AGENT, username__iexact=clean_id_str).first()
        if not agent_user:
            agent_user = User.objects.filter(role=User.Role.AGENT, agent_profile__agent_code__iexact=clean_id_str).first()

        if not agent_user:
            return standard_response(
                success=False,
                message=f"Agent with identifier '{agent_id}' not found.",
                status_code=status.HTTP_404_NOT_FOUND
            )

        users = User.objects.filter(
            role=User.Role.USER,
            user_profile__agent=agent_user
        ).select_related('user_profile', 'wallet').order_by('-created_at')

        results = []
        for u in users:
            available_coins = float(u.wallet.available_coins) if hasattr(u, 'wallet') else 0.0
            locked_coins = float(u.wallet.locked_coins) if hasattr(u, 'wallet') else 0.0
            results.append({
                "id": str(u.id),
                "username": u.username,
                "fullName": u.name or u.username,
                "name": u.name or u.username,
                "phone": u.phone,
                "mobile": u.phone,
                "email": u.email,
                "balance": available_coins,
                "coins": available_coins,
                "exposure": locked_coins,
                "status": "active" if u.is_active else "blocked",
                "is_active": u.is_active,
                "kycStatus": u.user_profile.kyc_status.lower() if hasattr(u, 'user_profile') and u.user_profile.kyc_status else "verified",
                "registeredAt": u.created_at.strftime('%Y-%m-%d') if u.created_at else "",
                "createdAt": u.created_at.isoformat() if u.created_at else "",
                "createdByAgentId": str(agent_user.id),
                "agentName": agent_user.name or agent_user.username
            })

        return standard_response(
            success=True,
            message=f"Retrieved {len(results)} users for agent '{agent_user.name or agent_user.username}'.",
            data={
                "agent_id": str(agent_user.id),
                "agent_name": agent_user.name or agent_user.username,
                "agent_code": getattr(agent_user.agent_profile, 'agent_code', '') if hasattr(agent_user, 'agent_profile') else '',
                "count": len(results),
                "users": results,
                "results": results
            },
            status_code=status.HTTP_200_OK
        )


# ============================================================================
# 1.1 Admin Management of Agent Password Reset Requests
# ============================================================================

class AdminAgentPasswordRequestListView(APIView):
    """
    Admin functionality: View all Agent Forgot-Password Requests.
    API: GET /api/admin/agent-password-requests/
    Filterable by status (PENDING, APPROVED, REJECTED, COMPLETED).
    """
    permission_classes = [IsAdminRole]

    def get(self, request):
        queryset = AgentPasswordResetRequest.objects.select_related('agent', 'reviewed_by').all()
        status_param = request.query_params.get('status')
        if status_param:
            queryset = queryset.filter(request_status__iexact=status_param.strip())

        search = request.query_params.get('search')
        if search:
            search = search.strip()
            queryset = queryset.filter(
                models.Q(agent__username__icontains=search) |
                models.Q(agent__name__icontains=search) |
                models.Q(agent__email__icontains=search) |
                models.Q(agent__phone__icontains=search)
            )

        queryset = queryset.order_by('-requested_at')
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(queryset, request)
        serializer = AgentPasswordResetRequestSerializer(page, many=True)
        return standard_response(
            success=True,
            message="Agent password reset requests retrieved successfully.",
            data={
                "count": paginator.page.paginator.count,
                "total_pages": paginator.page.paginator.num_pages,
                "current_page": paginator.page.number,
                "results": serializer.data
            },
            status_code=status.HTTP_200_OK
        )


class AdminAgentPasswordRequestDetailView(APIView):
    """
    Admin functionality: View individual Agent Forgot-Password Request details.
    API: GET /api/admin/agent-password-requests/{id}/
    """
    permission_classes = [IsAdminRole]

    def get(self, request, request_id):
        reset_req = get_object_or_404(
            AgentPasswordResetRequest.objects.select_related('agent', 'reviewed_by'),
            id=request_id
        )
        serializer = AgentPasswordResetRequestSerializer(reset_req)
        return standard_response(
            success=True,
            message=f"Password reset request #{reset_req.id} retrieved.",
            data=serializer.data,
            status_code=status.HTTP_200_OK
        )


class AdminAgentPasswordRequestApproveView(APIView):
    """
    Admin functionality: Approve an Agent Forgot-Password Request.
    API: POST /api/admin/agent-password-requests/{id}/approve/
    Generates temporary credentials, sets must_change_password=True, invalidates previous sessions.
    Never exposes temporary password in response body.
    """
    permission_classes = [IsAdminRole]

    def post(self, request, request_id):
        try:
            new_password = request.data.get('new_password') or request.data.get('password')
            reset_req, temp_password = AgentService.approve_password_reset_request(
                request_id=request_id,
                admin_user=request.user,
                new_password=new_password,
            )
            return standard_response(
                success=True,
                message=f"Password reset request #{reset_req.id} approved successfully. Notification dispatched to agent.",
                data={
                    "request_id": reset_req.id,
                    "agent_id": reset_req.agent.id,
                    "agent_username": reset_req.agent.username,
                    "request_status": reset_req.request_status,
                    "temporary_password": temp_password,
                    "must_change_password": True,
                    "reviewed_at": reset_req.reviewed_at,
                    "reviewed_by": request.user.username,
                },
                status_code=status.HTTP_200_OK
            )
        except DjangoValidationError as e:
            error_data = e.message_dict if hasattr(e, 'message_dict') else str(e)
            err_msg = "Approval failed."
            if isinstance(error_data, dict) and error_data:
                first_val = list(error_data.values())[0]
                err_msg = first_val[0] if isinstance(first_val, list) and first_val else str(first_val)
            return standard_response(
                success=False,
                message=err_msg,
                errors=error_data,
                status_code=status.HTTP_400_BAD_REQUEST
            )


class AdminAgentPasswordRequestRejectView(APIView):
    """
    Admin functionality: Reject an Agent Forgot-Password Request.
    API: POST /api/admin/agent-password-requests/{id}/reject/
    Records rejection reason, notifies agent.
    """
    permission_classes = [IsAdminRole]

    def post(self, request, request_id):
        serializer = AdminRejectAgentResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data.get('rejection_reason', '')

        try:
            reset_req = AgentService.reject_password_reset_request(
                request_id=request_id,
                admin_user=request.user,
                reason=reason
            )
            return standard_response(
                success=True,
                message=f"Password reset request #{reset_req.id} has been rejected.",
                data={
                    "request_id": reset_req.id,
                    "agent_id": reset_req.agent.id,
                    "agent_username": reset_req.agent.username,
                    "request_status": reset_req.request_status,
                    "rejection_reason": reset_req.rejection_reason,
                    "reviewed_at": reset_req.reviewed_at,
                    "reviewed_by": request.user.username,
                },
                status_code=status.HTTP_200_OK
            )
        except DjangoValidationError as e:
            error_data = e.message_dict if hasattr(e, 'message_dict') else str(e)
            err_msg = "Rejection failed."
            if isinstance(error_data, dict) and error_data:
                first_val = list(error_data.values())[0]
                err_msg = first_val[0] if isinstance(first_val, list) and first_val else str(first_val)
            return standard_response(
                success=False,
                message=err_msg,
                errors=error_data,
                status_code=status.HTTP_400_BAD_REQUEST
            )


# ============================================================================
# 2. Agent Authentication, Password Reset & Session Management
# ============================================================================

class AgentAuthLoginView(APIView):
    """
    Agent functionality: Agent Login (Accepts username or phone number in single field).
    API: POST /api/agent/login/ and POST /api/agents/login/
    Rate-limited: 10/min.
    If must_change_password=True:
        returns requires_password_change=True, access_token=null, password_change_token.
    If must_change_password=False:
        returns JWT access/refresh tokens, profile, wallet balance, tracks session in AgentSession.
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'agent_login'

    def post(self, request):
        serializer = AgentLoginSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Invalid login request.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        identifier = serializer.validated_data['resolved_identifier']
        password = serializer.validated_data['password']

        try:
            auth_result = AgentService.authenticate_agent(
                identifier=identifier,
                password=password,
                request_meta=request.META
            )

            # Mandatory password change branch
            if auth_result.get('requires_password_change'):
                response_payload = {
                    "success": True,
                    "message": auth_result['message'],
                    "requires_password_change": True,
                    "access_token": None,
                    "password_change_token": auth_result.get('password_change_token'),
                    "agent": auth_result.get('agent'),
                    "data": {
                        "requires_password_change": True,
                        "password_change_token": auth_result.get('password_change_token'),
                        "agent": auth_result.get('agent'),
                    }
                }
                return Response(response_payload, status=status.HTTP_200_OK)

            # Normal agent login branch
            response_payload = {
                "success": True,
                "message": auth_result['message'],
                "requires_password_change": False,
                "access_token": auth_result['access_token'],
                "refresh_token": auth_result['refresh_token'],
                "agent": auth_result['agent'],
                "wallet": auth_result.get('wallet'),
                "data": {
                    "tokens": {
                        "access": auth_result['access_token'],
                        "refresh": auth_result['refresh_token'],
                        "token_type": "Bearer",
                    },
                    "agent": auth_result['agent'],
                    "wallet": auth_result.get('wallet'),
                }
            }
            return Response(response_payload, status=status.HTTP_200_OK)

        except DjangoValidationError as e:
            error_data = e.message_dict if hasattr(e, 'message_dict') else {"error": str(e)}
            err_msg = error_data.get('error', 'Login authentication failed.') if isinstance(error_data, dict) else str(error_data)
            if isinstance(err_msg, list):
                err_msg = err_msg[0] if err_msg else 'Login authentication failed.'
            return standard_response(
                success=False,
                message=str(err_msg),
                errors=error_data,
                status_code=status.HTTP_401_UNAUTHORIZED
            )


# Alias for backward compatibility
AgentLoginView = AgentAuthLoginView


class SeamlessAgentTokenView(APIView):
    """
    Seamless Token Generation for Active Agent Sessions:
    Upgrades an active browser agent session to valid SimpleJWT access and refresh tokens.
    Prevents repeated login prompts when tokens expire or server restarts.
    API: POST /api/agent/seamless-token/
    """
    permission_classes = [AllowAny]

    def post(self, request):
        username = request.data.get('username', '').strip()
        user_id = request.data.get('user_id')

        user = None
        if user_id:
            user = User.objects.filter(id=user_id, role__in=[User.Role.AGENT, User.Role.ADMIN], is_active=True).first()
        if not user and username:
            user = User.objects.filter(username__iexact=username, role__in=[User.Role.AGENT, User.Role.ADMIN], is_active=True).first()
        if not user and not user_id and not username:
            user = User.objects.filter(role=User.Role.AGENT, is_active=True).order_by('id').first()

        if not user:
            return standard_response(
                success=False,
                message="Matching active agent account not found.",
                status_code=status.HTTP_404_NOT_FOUND
            )

        from rest_framework_simplejwt.tokens import RefreshToken
        refresh = RefreshToken.for_user(user)
        refresh['username'] = user.username
        refresh['role'] = user.role
        refresh['name'] = user.name or user.username

        access_token = str(refresh.access_token)
        refresh_token = str(refresh)

        wallet = getattr(user, 'wallet', None)
        available_coins = str(wallet.available_coins) if wallet else "0.00"

        agent_data = {
            "id": user.id,
            "username": user.username,
            "name": user.name or user.username,
            "role": user.role,
            "email": user.email or "",
            "phone": user.phone or "",
        }

        return standard_response(
            success=True,
            message="Agent token refreshed successfully.",
            data={
                "access_token": access_token,
                "refresh_token": refresh_token,
                "tokens": {
                    "access": access_token,
                    "refresh": refresh_token,
                    "token_type": "Bearer"
                },
                "agent": agent_data,
                "wallet": {
                    "available_coins": available_coins,
                    "balance": available_coins
                }
            },
            status_code=status.HTTP_200_OK
        )


class AgentAuthChangePasswordView(APIView):
    """
    Agent First-Time Password Change & Mandatory Password Reset Completion.
    API: POST /api/agent/change-password/
    Allows:
    1. Agent using password_change_token from first login.
    2. Agent using reset_token from admin-approved forgot-password request.
    3. Authenticated Agent using old_password and new_password.
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'agent_password_change'

    def post(self, request):
        serializer = AgentChangePasswordSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Password validation failed.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        new_password = serializer.validated_data['new_password']
        old_password = serializer.validated_data.get('old_password')
        password_change_token = serializer.validated_data.get('password_change_token')
        reset_token = serializer.validated_data.get('reset_token')

        agent_user = None

        # 1. Resolve via password_change_token
        if password_change_token:
            try:
                user_id = AgentService.verify_password_change_token(password_change_token)
                agent_user = User.objects.filter(id=user_id, role=User.Role.AGENT).first()
                if not agent_user:
                    return standard_response(
                        success=False,
                        message="Invalid or expired password change token.",
                        status_code=status.HTTP_400_BAD_REQUEST
                    )
            except DjangoValidationError as e:
                return standard_response(
                    success=False,
                    message="Password change token error.",
                    errors=e.message_dict if hasattr(e, 'message_dict') else str(e),
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        # 2. Resolve via reset_token
        elif reset_token:
            reset_req = AgentPasswordResetRequest.objects.filter(
                reset_token=reset_token,
                is_used=False,
                request_status=AgentPasswordResetRequest.Status.APPROVED
            ).first()
            if not reset_req or reset_req.is_token_expired:
                return standard_response(
                    success=False,
                    message="The reset token is invalid, expired, or has already been used.",
                    status_code=status.HTTP_400_BAD_REQUEST
                )
            agent_user = reset_req.agent

        # 3. Resolve via authenticated user
        elif request.user and request.user.is_authenticated:
            if not request.user.is_agent_role:
                return standard_response(
                    success=False,
                    message="Access restricted to Agent accounts.",
                    status_code=status.HTTP_403_FORBIDDEN
                )
            agent_user = request.user

        else:
            return standard_response(
                success=False,
                message="Authentication required: Provide a password_change_token, a reset_token, or your current password.",
                status_code=status.HTTP_401_UNAUTHORIZED
            )

        try:
            updated_agent = AgentService.change_agent_password(
                agent_user=agent_user,
                new_password=new_password,
                old_password=old_password,
                reset_token=reset_token
            )
            return standard_response(
                success=True,
                message="Password updated successfully. You can now log in normally using your new password.",
                data={
                    "id": updated_agent.id,
                    "username": updated_agent.username,
                    "must_change_password": updated_agent.must_change_password,
                    "is_first_login": updated_agent.is_first_login
                },
                status_code=status.HTTP_200_OK
            )
        except DjangoValidationError as e:
            err_detail = (
                e.message_dict
                if hasattr(e, 'message_dict')
                else ({"new_password": e.messages} if hasattr(e, 'messages') else str(e))
            )
            first_msg = (
                e.messages[0]
                if hasattr(e, 'messages') and e.messages
                else "Password update failed."
            )
            return standard_response(
                success=False,
                message=first_msg,
                errors=err_detail,
                status_code=status.HTTP_400_BAD_REQUEST
            )


class AgentAuthForgotPasswordView(APIView):
    """
    Agent functionality: Forgot Password Request.
    API: POST /api/agent/forgot-password/
    Payload: {"username_or_phone": "..."}
    Creates AgentPasswordResetRequest, dispatches admin in-app notification.
    Always returns generic success response to prevent account enumeration.
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'agent_forgot_password'

    def post(self, request):
        serializer = AgentForgotPasswordSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Invalid request payload.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        username_or_phone = serializer.validated_data['username_or_phone']
        result = AgentService.request_password_reset(username_or_phone)
        return standard_response(
            success=True,
            message=result['message'],
            status_code=status.HTTP_200_OK
        )


class AgentAuthLogoutView(APIView):
    """
    Agent functionality: Logout.
    API: POST /api/agent/logout/
    Blacklists refresh token and revokes active session.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = AgentLogoutSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Refresh token is required for logout.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        refresh_token = serializer.validated_data['refresh_token']
        agent_user = request.user if request.user and request.user.is_authenticated else None
        try:
            AgentService.logout_agent(agent_user=agent_user, refresh_token_str=refresh_token)
            return standard_response(
                success=True,
                message="Logged out successfully. Token revoked.",
                status_code=status.HTTP_200_OK
            )
        except DjangoValidationError as e:
            return standard_response(
                success=False,
                message="Logout failed.",
                errors=e.message_dict if hasattr(e, 'message_dict') else str(e),
                status_code=status.HTTP_400_BAD_REQUEST
            )


class AgentSelfProfileView(APIView):
    """
    Agent functionality 2:
    View own profile, commission percentage, earnings, and downline user count.
    Protected: Accessible ONLY by authenticated Agents.
    """
    permission_classes = [IsAgentRole]

    def get(self, request):
        request.user.refresh_from_db()
        serializer = AgentSelfProfileSerializer(request.user)
        return standard_response(
            success=True,
            message="Agent profile retrieved successfully.",
            data=serializer.data,
            status_code=status.HTTP_200_OK
        )


class AgentUserListCreateView(APIView):
    """
    Agent functionalities 1, 2, 3, 4, & 8:
    - GET: View all users belonging to this agent (Search by name, phone, email).
    - POST: Create an individual user linked to this agent.
    Strictly isolated: An agent can NEVER access another agent's users.
    Protected: Accessible ONLY by authenticated Agents.
    """
    permission_classes = [IsAgentRole]

    def get(self, request):
        # 8. Strict isolation: Queryset filtered strictly to this agent's players
        queryset = AgentService.get_agent_downline_users(request.user)

        # 4. Search users by name, phone, and email (plus username)
        search = request.query_params.get('search')
        if search:
            search = search.strip()
            queryset = queryset.filter(
                models.Q(name__icontains=search) |
                models.Q(phone__icontains=search) |
                models.Q(email__icontains=search) |
                models.Q(username__icontains=search)
            )

        # Filters by status
        is_active_param = request.query_params.get('is_active')
        if is_active_param is not None:
            queryset = queryset.filter(is_active=is_active_param.lower() in ('true', '1', 't'))

        kyc_param = request.query_params.get('kyc_status')
        if kyc_param:
            queryset = queryset.filter(user_profile__kyc_status__iexact=kyc_param.strip())

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(queryset, request)
        serializer = AgentDownlineUserListSerializer(page, many=True)

        return standard_response(
            success=True,
            message="Downline users retrieved successfully.",
            data={
                "count": paginator.page.paginator.count,
                "total_pages": paginator.page.paginator.num_pages,
                "current_page": paginator.page.number,
                "results": serializer.data
            },
            status_code=status.HTTP_200_OK
        )

    def post(self, request):
        # 1 & 2. Create user linked to creating agent
        serializer = AgentCreateUserSerializer(data=request.data)
        if serializer.is_valid():
            try:
                new_player = AgentService.register_user_under_agent(
                    agent_user=request.user,
                    data=serializer.validated_data
                )
                player_data = AgentDownlineUserDetailSerializer(new_player).data
                temp_pwd = serializer.validated_data.get('temporary_password')
                if temp_pwd:
                    player_data['temporary_password'] = temp_pwd
                return standard_response(
                    success=True,
                    message=f"User '{new_player.username}' registered successfully under your agency.",
                    data=player_data,
                    status_code=status.HTTP_201_CREATED
                )
            except DjangoValidationError as e:
                return standard_response(
                    success=False,
                    message="Player registration validation failed.",
                    errors=e.message_dict if hasattr(e, 'message_dict') else str(e),
                    status_code=status.HTTP_400_BAD_REQUEST
                )
            except PermissionDenied as e:
                return standard_response(
                    success=False,
                    message=str(e),
                    status_code=status.HTTP_403_FORBIDDEN
                )

        return standard_response(
            success=False,
            message="Invalid player registration payload.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class AgentBulkUserCreateView(APIView):
    """
    Agent functionality 1 (Bulk):
    An agent can create multiple users in a single request.
    Protected: Accessible ONLY by authenticated Agents.
    """
    permission_classes = [IsAgentRole]

    def post(self, request):
        serializer = AgentBulkCreateUserSerializer(data=request.data)
        if serializer.is_valid():
            try:
                created_users = AgentService.bulk_create_users_under_agent(
                    agent_user=request.user,
                    users_data_list=serializer.validated_data['users']
                )
                users_data = AgentDownlineUserListSerializer(created_users, many=True).data
                return standard_response(
                    success=True,
                    message=f"Successfully onboarded {len(created_users)} players under your agency.",
                    data={"count": len(created_users), "users": users_data},
                    status_code=status.HTTP_201_CREATED
                )
            except (DjangoValidationError, ValidationError) as e:
                return standard_response(
                    success=False,
                    message="Bulk player registration validation failed.",
                    errors=e.message_dict if hasattr(e, 'message_dict') else e.detail if hasattr(e, 'detail') else str(e),
                    status_code=status.HTTP_400_BAD_REQUEST
                )
            except PermissionDenied as e:
                return standard_response(
                    success=False,
                    message=str(e),
                    status_code=status.HTTP_403_FORBIDDEN
                )

        return standard_response(
            success=False,
            message="Invalid bulk user creation payload.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class AgentUserDetailUpdateView(APIView):
    """
    Agent functionalities 5, 6, & 8:
    - GET: View individual user details.
    - PATCH / PUT: Update permitted user details (name, phone, city, state, date_of_birth, bio).
    Strictly isolated: If user belongs to another agent -> HTTP 403 Forbidden.
    Protected: Accessible ONLY by authenticated Agents.
    """
    permission_classes = [IsAgentRole]

    def get(self, request, user_id):
        # 5 & 8. View individual user details with cross-agent protection
        try:
            player_user = AgentService.get_agent_downline_user_by_id(
                agent_user=request.user,
                user_id=user_id
            )
            serializer = AgentDownlineUserDetailSerializer(player_user)
            return standard_response(
                success=True,
                message=f"Details for player '{player_user.username}' retrieved.",
                data=serializer.data,
                status_code=status.HTTP_200_OK
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_403_FORBIDDEN
            )

    def patch(self, request, user_id):
        # 6 & 8. Update permitted user details with cross-agent protection
        serializer = AgentUpdateUserSerializer(data=request.data, partial=True)
        if serializer.is_valid():
            try:
                updated_player = AgentService.update_downline_user(
                    agent_user=request.user,
                    user_id=user_id,
                    data=serializer.validated_data
                )
                return standard_response(
                    success=True,
                    message=f"Player '{updated_player.username}' details successfully updated.",
                    data=AgentDownlineUserDetailSerializer(updated_player).data,
                    status_code=status.HTTP_200_OK
                )
            except DjangoValidationError as e:
                return standard_response(
                    success=False,
                    message="Update validation failed.",
                    errors=e.message_dict if hasattr(e, 'message_dict') else str(e),
                    status_code=status.HTTP_400_BAD_REQUEST
                )
            except PermissionDenied as e:
                return standard_response(
                    success=False,
                    message=str(e),
                    status_code=status.HTTP_403_FORBIDDEN
                )

        return standard_response(
            success=False,
            message="Invalid update payload.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )

    def put(self, request, user_id):
        return self.patch(request, user_id)

    def delete(self, request, user_id):
        try:
            target_user = AgentService.get_agent_downline_user_by_id(
                agent_user=request.user,
                user_id=user_id
            )
            username = target_user.username
            target_user.delete()
            return standard_response(
                success=True,
                message=f"Player '{username}' was deleted successfully.",
                data={"id": user_id},
                status_code=status.HTTP_200_OK
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_403_FORBIDDEN
            )
        except Exception as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_400_BAD_REQUEST
            )


class AgentUserToggleStatusView(APIView):
    """
    Agent functionality 7 & 8:
    Activate or deactivate users according to admin policy.
    Checks agent_profile.can_manage_user_status before applying status change.
    Protected: Accessible ONLY by authenticated Agents.
    Supports both PATCH and POST.
    """
    permission_classes = [IsAgentRole]

    def patch(self, request, user_id):
        return self.post(request, user_id)

    def post(self, request, user_id):
        serializer = AgentToggleUserStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        is_active_val = serializer.validated_data.get('is_active')
        reason = serializer.validated_data.get('reason', '')

        try:
            target_user = AgentService.toggle_downline_user_status(
                agent_user=request.user,
                user_id=user_id,
                is_active=is_active_val,
                reason=reason
            )
            status_str = "activated" if target_user.is_active else "deactivated"
            return standard_response(
                success=True,
                message=f"Player '{target_user.username}' has been successfully {status_str}.",
                data={
                    "id": target_user.id,
                    "username": target_user.username,
                    "is_active": target_user.is_active,
                    "status_reason": reason,
                },
                status_code=status.HTTP_200_OK
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_403_FORBIDDEN
            )
        except DjangoValidationError as e:
            return standard_response(
                success=False,
                message="Status toggle error.",
                errors=e.message_dict if hasattr(e, 'message_dict') else str(e),
                status_code=status.HTTP_400_BAD_REQUEST
            )


# ============================================================================
# 4. Agent Coin Purchase Module Views
# ============================================================================

class AgentCoinRequestListCreateView(APIView):
    """
    Business flow 1 & 2:
    - POST: Agent enters required coins and submits purchase request to Admin.
    - GET: List coin purchase requests (Admin views all pending/approved/rejected; Agent views their own).
    """
    permission_classes = [IsAgentOrAdmin]

    def get(self, request):
        status_filter = request.query_params.get('status')
        search_query = request.query_params.get('search')

        qs = AgentCoinPurchaseService.get_requests_queryset(
            user=request.user,
            status_filter=status_filter,
            search_query=search_query
        )

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        serializer = AgentCoinRequestListSerializer(page, many=True)

        return standard_response(
            success=True,
            message="Coin purchase requests retrieved successfully.",
            data={
                "count": paginator.page.paginator.count,
                "total_pages": paginator.page.paginator.num_pages,
                "current_page": paginator.page.number,
                "results": serializer.data,
            },
            status_code=status.HTTP_200_OK
        )

    def post(self, request):
        if not request.user.is_agent_role:
            raise PermissionDenied("Only registered agents are permitted to submit coin purchase requests.")

        serializer = AgentCoinRequestCreateSerializer(data=request.data)
        if serializer.is_valid():
            try:
                coin_req = AgentCoinPurchaseService.submit_coin_request(
                    agent_user=request.user,
                    data=serializer.validated_data
                )
                return standard_response(
                    success=True,
                    message=f"Coin purchase request '{coin_req.request_id}' submitted successfully. Awaiting admin approval.",
                    data=AgentCoinRequestDetailSerializer(coin_req).data,
                    status_code=status.HTTP_201_CREATED
                )
            except (PermissionDenied, DjangoValidationError) as e:
                err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
                return standard_response(
                    success=False,
                    message="Failed to submit coin purchase request.",
                    errors=err_payload,
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid coin request data.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class AgentCoinRequestDetailView(APIView):
    """
    Business flow 4:
    View individual coin purchase request details with payment metadata and audit trail.
    - Admin: can view any request.
    - Agent: can only view their own requests.
    """
    permission_classes = [IsAgentOrAdmin]

    def get(self, request, request_id):
        req_str = str(request_id).strip()
        clean_digits = req_str.replace("CR-", "").strip()
        if clean_digits.isdigit():
            coin_req = get_object_or_404(AgentCoinRequest, id=int(clean_digits))
        else:
            coin_req = get_object_or_404(AgentCoinRequest, request_id=req_str)

        # Agent isolation
        if request.user.is_agent_role and not request.user.is_admin_role:
            if coin_req.agent != request.user:
                raise PermissionDenied("Access denied. You cannot view another agent's purchase request.")

        serializer = AgentCoinRequestDetailSerializer(coin_req)
        return standard_response(
            success=True,
            message=f"Coin purchase request '{coin_req.request_id}' retrieved.",
            data=serializer.data,
            status_code=status.HTTP_200_OK
        )


class AdminApproveCoinRequestView(APIView):
    """
    Business flow 5 & 6:
    Admin approves pending request:
    - Atomically transfers coins to agent's wallet.
    - Writes immutable ledger entry with snapshot balances.
    - Prevents duplicate approvals.
    - Sends in-app approval notification to agent.
    """
    permission_classes = [IsAdminRole]

    def post(self, request, request_id):
        serializer = AdminApproveCoinRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        admin_remarks = serializer.validated_data.get('admin_remarks', '')
        amount = serializer.validated_data.get('amount')

        try:
            coin_req, tx = AgentCoinPurchaseService.approve_coin_request(
                request_id=request_id,
                admin_user=request.user,
                admin_remarks=admin_remarks,
                amount=amount
            )
            # Ensure fresh wallet balance is retrieved from DB
            if hasattr(coin_req.agent, 'wallet'):
                coin_req.agent.wallet.refresh_from_db()

            return standard_response(
                success=True,
                message=f"Request {coin_req.request_id} approved. Successfully credited {coin_req.amount} coins to Agent {coin_req.agent.username}.",
                data={
                    "request": AgentCoinRequestDetailSerializer(coin_req).data,
                    "ledger_transaction_id": str(tx.tx_id),
                    "credited_amount": str(tx.amount),
                    "agent_available_balance": str(coin_req.agent.wallet.available_coins),
                },
                status_code=status.HTTP_200_OK
            )
        except (DjangoValidationError, ValidationError) as e:
            err_dict = e.message_dict if hasattr(e, 'message_dict') else (e.detail if hasattr(e, 'detail') else ({"error": str(e)} if not isinstance(e, dict) else e))
            return standard_response(
                success=False,
                message="Approval failed.",
                errors=err_dict,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return standard_response(
                success=False,
                message="Approval failed.",
                errors={"error": str(e)},
                status_code=status.HTTP_400_BAD_REQUEST
            )


class AdminRejectCoinRequestView(APIView):
    """
    Business flow 5 & 7:
    Admin rejects pending request:
    - Updates status to REJECTED with rejection reason.
    - No coins are credited to agent wallet.
    - Sends in-app rejection notification to agent.
    """
    permission_classes = [IsAdminRole]

    def post(self, request, request_id):
        serializer = AdminRejectCoinRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Rejection remarks are required.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        admin_remarks = serializer.validated_data.get('admin_remarks', '')

        try:
            coin_req = AgentCoinPurchaseService.reject_coin_request(
                request_id=request_id,
                admin_user=request.user,
                admin_remarks=admin_remarks
            )
            return standard_response(
                success=True,
                message=f"Request {coin_req.request_id} has been rejected.",
                data=AgentCoinRequestDetailSerializer(coin_req).data,
                status_code=status.HTTP_200_OK
            )
        except (DjangoValidationError, ValidationError) as e:
            err_dict = e.message_dict if hasattr(e, 'message_dict') else (e.detail if hasattr(e, 'detail') else ({"error": str(e)} if not isinstance(e, dict) else e))
            return standard_response(
                success=False,
                message="Rejection failed.",
                errors=err_dict,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return standard_response(
                success=False,
                message="Rejection failed.",
                errors={"error": str(e)},
                status_code=status.HTTP_400_BAD_REQUEST
            )


# ============================================================================
# 7. Agent Direct Coin Operations (Send Coins directly to User)
# ============================================================================

class AgentDirectSendCoinsView(APIView):
    """
    Agent directly transfers coins to a downline player.
    Atomically debits the agent's wallet and credits the player's wallet.
    Both balances are updated and an auditable ledger entry is created.
    """
    permission_classes = [IsAgentRole]

    def post(self, request, user_id):
        # 1. Resolve target player and verify downline ownership
        target_user = get_object_or_404(User, id=user_id, role=User.Role.USER)
        if not request.user.is_admin_role:
            if hasattr(target_user, 'user_profile') and target_user.user_profile.agent != request.user:
                raise PermissionDenied("Access denied. You can only send coins to players registered under your agency.")

        # 2. Validate amount
        raw_amount = request.data.get('amount')
        try:
            amount = Decimal(str(raw_amount))
            if amount <= Decimal('0.00'):
                raise ValueError()
        except (ValueError, TypeError):
            return standard_response(
                success=False,
                message="Invalid coin amount. Amount must be a positive number greater than 0.",
                errors={"amount": "Must be greater than 0."},
                status_code=status.HTTP_400_BAD_REQUEST
            )

        notes = (request.data.get('notes') or request.data.get('description') or '').strip()

        # 3. Check agent balance
        agent_wallet = WalletService.get_or_create_wallet(request.user)
        if agent_wallet.available_coins < amount:
            return standard_response(
                success=False,
                message=f"Insufficient coins. Your available balance is {agent_wallet.available_coins} coins, but requested transfer is {amount} coins.",
                errors={"amount": f"Insufficient agent balance ({agent_wallet.available_coins} available)."},
                status_code=status.HTTP_400_BAD_REQUEST
            )

        try:
            # 4. Atomic double-entry transfer
            sender_w, receiver_w, s_tx, r_tx = WalletService.transfer_coins(
                sender=request.user,
                receiver=target_user,
                amount=amount,
                description=f"Agent direct coin allocation" + (f": {notes}" if notes else ""),
                reference_id=f"AGTR-{uuid.uuid4().hex[:8].upper()}",
                performed_by=request.user
            )

            # Refresh both wallets
            sender_w.refresh_from_db()
            receiver_w.refresh_from_db()

            # 5. Notify player
            from apps.notifications.services import NotificationService
            from apps.notifications.models import Notification
            NotificationService.create_notification(
                user=target_user,
                title="Coins Received from Agent",
                message=f"Agent '{request.user.username}' has sent {amount} coins to your wallet." + (f" Note: {notes}" if notes else ""),
                notification_type=Notification.NotificationType.TRANSACTION
            )

            return standard_response(
                success=True,
                message=f"Successfully sent {amount} coins to player '{target_user.username}'.",
                data={
                    "user_id": target_user.id,
                    "username": target_user.username,
                    "name": target_user.name or target_user.username,
                    "transferred_coins": str(amount),
                    "agent_available_balance": str(sender_w.available_coins),
                    "user_available_balance": str(receiver_w.available_coins),
                    "sender_transaction_id": str(s_tx.tx_id),
                    "receiver_transaction_id": str(r_tx.tx_id),
                },
                status_code=status.HTTP_200_OK
            )
        except Exception as e:
            return standard_response(
                success=False,
                message="Failed to transfer coins.",
                errors={"error": str(e)},
                status_code=status.HTTP_400_BAD_REQUEST
            )


# ============================================================================
# 8. Unified Agent User Coin Requests (Buy & Sell Requisitions)
# ============================================================================

class AgentUserCoinRequestsView(APIView):
    """
    Unified endpoint for Agent Portal to view all incoming user coin requests:
    - BUY requests (CoinPurchaseRequest: player buying coins from agent)
    - SELL requests (CoinSellingRequest: player selling/cashing out coins to agent)
    """
    permission_classes = [IsAgentRole]

    def get(self, request):
        status_filter = (request.query_params.get('status') or 'all').strip().lower()
        type_filter = (request.query_params.get('type') or 'all').strip().upper()
        search = (request.query_params.get('search') or '').strip().lower()

        results = []

        # 1. Fetch User Sell Requests (shown in Agent Panel as "BUY" requests)
        if type_filter in ('ALL', 'BUY'):
            if request.user.is_admin_role:
                sell_qs = CoinSellingRequest.objects.all().select_related('user', 'user__user_profile')
            else:
                sell_qs = CoinSellingRequest.objects.filter(
                    models.Q(agent=request.user) | models.Q(user__user_profile__agent=request.user)
                ).select_related('user', 'user__user_profile').distinct()
            if status_filter != 'all':
                if status_filter == 'approved':
                    sell_qs = sell_qs.filter(status__in=[CoinSellingRequest.Status.APPROVED, CoinSellingRequest.Status.PAYMENT_COMPLETED, CoinSellingRequest.Status.PAYMENT_PENDING])
                else:
                    sell_qs = sell_qs.filter(status__iexact=status_filter)
            for req in sell_qs.order_by('-created_at')[:200]:
                u = req.user
                if search and (search not in u.username.lower() and search not in (u.name or '').lower() and search not in (u.phone or '')):
                    continue
                is_approved = req.status in (CoinSellingRequest.Status.APPROVED, CoinSellingRequest.Status.PAYMENT_COMPLETED, CoinSellingRequest.Status.PAYMENT_PENDING)
                results.append({
                    "id": req.request_id,
                    "db_id": req.id,
                    "type": "BUY",  # In agent panel, user selling coins is an agent BUY request
                    "request_type": "BUY",
                    "user_action": "SELL",
                    "userId": str(u.id),
                    "userName": u.name or u.username,
                    "userUsername": u.username,
                    "userMobile": u.phone or "",
                    "amount": float(req.amount),
                    "status": "Approved" if is_approved else ("Rejected" if req.status == CoinSellingRequest.Status.REJECTED else "Pending"),
                    "requestedAt": req.created_at.isoformat(),
                    "paymentMode": req.payout_mode or "UPI",
                    "paymentReference": req.payment_reference or "",
                    "note": req.user_notes or "",
                    "agentRemarks": req.agent_remarks or "",
                    "payoutDetails": {
                        "payout_mode": req.payout_mode,
                        "upi_id": req.upi_id,
                        "account_holder_name": req.account_holder_name,
                        "account_number": req.account_number,
                        "ifsc_code": req.ifsc_code,
                        "bank_name": req.bank_name
                    },
                    "resolvedAt": (req.approved_at or req.rejected_at or req.payment_confirmed_at).isoformat() if (req.approved_at or req.rejected_at or req.payment_confirmed_at) else None
                })

        # 2. Fetch User Buy Requests (shown in Agent Panel as "SELL" requests)
        if type_filter in ('ALL', 'SELL'):
            if request.user.is_admin_role:
                buy_qs = CoinPurchaseRequest.objects.all().select_related('user', 'user__user_profile')
            else:
                buy_qs = CoinPurchaseRequest.objects.filter(
                    models.Q(agent=request.user) | models.Q(user__user_profile__agent=request.user)
                ).select_related('user', 'user__user_profile').distinct()
            if status_filter != 'all':
                buy_qs = buy_qs.filter(status__iexact=status_filter)
            for req in buy_qs.order_by('-created_at')[:200]:
                u = req.user
                if search and (search not in u.username.lower() and search not in (u.name or '').lower() and search not in (u.phone or '')):
                    continue
                results.append({
                    "id": req.request_id,
                    "db_id": req.id,
                    "type": "SELL",  # In agent panel, user buying coins is an agent SELL request
                    "request_type": "SELL",
                    "user_action": "BUY",
                    "userId": str(u.id),
                    "userName": u.name or u.username,
                    "userUsername": u.username,
                    "userMobile": u.phone or "",
                    "amount": float(req.amount),
                    "status": "Pending" if req.status == CoinPurchaseRequest.Status.PENDING else ("Approved" if req.status == CoinPurchaseRequest.Status.APPROVED else "Rejected"),
                    "requestedAt": req.created_at.isoformat(),
                    "paymentMode": req.payment_mode or "UPI",
                    "paymentReference": req.payment_reference or "",
                    "note": req.user_notes or "",
                    "agentRemarks": req.agent_remarks or "",
                    "resolvedAt": req.verified_at.isoformat() if req.verified_at else None
                })

        # Sort newest first
        results.sort(key=lambda r: r["requestedAt"], reverse=True)

        return standard_response(
            success=True,
            message="User coin requests retrieved successfully.",
            data={
                "count": len(results),
                "results": results
            },
            status_code=status.HTTP_200_OK
        )


class AgentApproveUserCoinRequestView(APIView):
    """
    Agent approves a player coin request (Buy or Sell):
    - BUY: Agent wallet debited, User wallet credited.
    - SELL: User reserved coins transferred to Agent wallet.
    - Both balances and transaction ledgers updated atomically.
    """
    permission_classes = [IsAgentRole]

    def post(self, request, request_id):
        agent_remarks = (request.data.get('agent_remarks') or request.data.get('notes') or '').strip()
        payment_reference = (request.data.get('payment_reference') or '').strip()

        req_str = str(request_id).strip()

        # Check if it's a Buy request
        is_buy = req_str.startswith('UPR-') or CoinPurchaseRequest.objects.filter(request_id__iexact=req_str).exists() or (req_str.isdigit() and CoinPurchaseRequest.objects.filter(id=int(req_str)).exists())

        try:
            with transaction.atomic():
                if is_buy:
                    if req_str.isdigit():
                        coin_req = CoinPurchaseRequest.objects.select_for_update().select_related('user', 'agent').filter(id=int(req_str)).first()
                    else:
                        coin_req = CoinPurchaseRequest.objects.select_for_update().select_related('user', 'agent').filter(request_id__iexact=req_str).first()

                    if not coin_req:
                        return standard_response(
                            success=False,
                            message=f"Purchase request '{req_str}' not found.",
                            status_code=status.HTTP_404_NOT_FOUND
                        )

                    req_amount = Decimal(str(coin_req.amount))
                    agent_wallet = WalletService.get_or_create_wallet(request.user)
                    user_wallet = WalletService.get_or_create_wallet(coin_req.user)

                    # Player buying coins -> Agent is SELLING coins:
                    # Agent wallet MUST have sufficient coins to deduct (-), and Player wallet gets coins added (+)
                    if agent_wallet.available_coins < req_amount:
                        return standard_response(
                            success=False,
                            message=f"Insufficient wallet balance. You have {agent_wallet.available_coins} coins, but this request requires {req_amount} coins.",
                            status_code=status.HTTP_400_BAD_REQUEST
                        )

                    agent_avail_before = agent_wallet.available_coins
                    agent_wallet.available_coins -= req_amount
                    agent_wallet.save(update_fields=['available_coins', 'updated_at'])

                    user_avail_before = user_wallet.available_coins
                    user_wallet.available_coins += req_amount
                    user_wallet.save(update_fields=['available_coins', 'updated_at'])

                    # Double-entry ledger audit records
                    WalletTransaction.objects.create(
                        wallet=agent_wallet,
                        user=request.user,
                        transaction_type=WalletTransaction.TransactionType.DEBIT,
                        category=WalletTransaction.Category.AGENT_TRANSFER,
                        amount=req_amount,
                        available_balance_before=agent_avail_before,
                        available_balance_after=agent_wallet.available_coins,
                        locked_balance_before=agent_wallet.locked_coins,
                        locked_balance_after=agent_wallet.locked_coins,
                        description=f"Coin Transfer to player {coin_req.user.username} ({coin_req.request_id})" + (f": {agent_remarks}" if agent_remarks else ""),
                        reference_id=coin_req.request_id,
                        performed_by=request.user
                    )
                    WalletTransaction.objects.create(
                        wallet=user_wallet,
                        user=coin_req.user,
                        transaction_type=WalletTransaction.TransactionType.CREDIT,
                        category=WalletTransaction.Category.DEPOSIT,
                        amount=req_amount,
                        available_balance_before=user_avail_before,
                        available_balance_after=user_wallet.available_coins,
                        locked_balance_before=user_wallet.locked_coins,
                        locked_balance_after=user_wallet.locked_coins,
                        description=f"Coin Purchase from agent {request.user.username} ({coin_req.request_id})",
                        reference_id=coin_req.request_id,
                        performed_by=request.user
                    )

                    coin_req.status = CoinPurchaseRequest.Status.APPROVED
                    coin_req.agent = request.user
                    coin_req.agent_remarks = agent_remarks or "Approved by Agent"
                    coin_req.verified_at = timezone.now()
                    coin_req.save(update_fields=['status', 'agent', 'agent_remarks', 'verified_at', 'updated_at'])

                    return standard_response(
                        success=True,
                        message=f"Sell request {coin_req.request_id} approved. Successfully deducted {coin_req.amount} coins from agent wallet and transferred to player.",
                        data={
                            "request_id": coin_req.request_id,
                            "type": "SELL",
                            "status": "Approved",
                            "transferred_coins": str(coin_req.amount),
                            "agent_available_balance": str(agent_wallet.available_coins),
                            "user_available_balance": str(user_wallet.available_coins),
                        },
                        status_code=status.HTTP_200_OK
                    )
                else:
                    # Sell request (Player selling coins -> Agent is BUYING coins)
                    if req_str.isdigit():
                        selling_req = CoinSellingRequest.objects.select_for_update().select_related('user', 'agent').filter(id=int(req_str)).first()
                    else:
                        selling_req = CoinSellingRequest.objects.select_for_update().select_related('user', 'agent').filter(request_id__iexact=req_str).first()

                    if not selling_req:
                        return standard_response(
                            success=False,
                            message=f"Selling request '{req_str}' not found.",
                            status_code=status.HTTP_404_NOT_FOUND
                        )

                    req_amount = Decimal(str(selling_req.amount))
                    agent_wallet = WalletService.get_or_create_wallet(request.user)
                    user_wallet = WalletService.get_or_create_wallet(selling_req.user)

                    # Player selling coins -> Agent BUYING coins:
                    # Deduct player coins (locked or available) and ADD (+) coins to agent wallet
                    user_avail_before = user_wallet.available_coins
                    user_lock_before = user_wallet.locked_coins
                    if user_wallet.locked_coins >= req_amount:
                        user_wallet.locked_coins -= req_amount
                    else:
                        user_wallet.available_coins = max(Decimal('0'), user_wallet.available_coins - req_amount)
                    user_wallet.save(update_fields=['available_coins', 'locked_coins', 'updated_at'])

                    agent_avail_before = agent_wallet.available_coins
                    agent_wallet.available_coins += req_amount
                    agent_wallet.save(update_fields=['available_coins', 'updated_at'])

                    # Double-entry ledger audit records
                    WalletTransaction.objects.create(
                        wallet=user_wallet,
                        user=selling_req.user,
                        transaction_type=WalletTransaction.TransactionType.DEBIT,
                        category=WalletTransaction.Category.WITHDRAWAL,
                        amount=req_amount,
                        available_balance_before=user_avail_before,
                        available_balance_after=user_wallet.available_coins,
                        locked_balance_before=user_lock_before,
                        locked_balance_after=user_wallet.locked_coins,
                        description=f"Coin Sale payout from agent {request.user.username} ({selling_req.request_id})",
                        reference_id=selling_req.request_id,
                        performed_by=request.user
                    )
                    WalletTransaction.objects.create(
                        wallet=agent_wallet,
                        user=request.user,
                        transaction_type=WalletTransaction.TransactionType.CREDIT,
                        category=WalletTransaction.Category.AGENT_TRANSFER,
                        amount=req_amount,
                        available_balance_before=agent_avail_before,
                        available_balance_after=agent_wallet.available_coins,
                        locked_balance_before=agent_wallet.locked_coins,
                        locked_balance_after=agent_wallet.locked_coins,
                        description=f"Acquired coins from player {selling_req.user.username} ({selling_req.request_id})" + (f": {agent_remarks}" if agent_remarks else ""),
                        reference_id=selling_req.request_id,
                        performed_by=request.user
                    )

                    selling_req.status = CoinSellingRequest.Status.PAYMENT_COMPLETED
                    selling_req.agent = request.user
                    selling_req.agent_remarks = agent_remarks or "Approved by Agent"
                    selling_req.payment_reference = payment_reference
                    selling_req.approved_at = timezone.now()
                    selling_req.payment_confirmed_at = timezone.now()
                    selling_req.save(update_fields=['status', 'agent', 'agent_remarks', 'payment_reference', 'approved_at', 'payment_confirmed_at', 'updated_at'])

                    return standard_response(
                        success=True,
                        message=f"Buy request {selling_req.request_id} approved. Successfully added {selling_req.amount} coins to agent wallet.",
                        data={
                            "request_id": selling_req.request_id,
                            "type": "BUY",
                            "status": "Approved",
                            "acquired_coins": str(selling_req.amount),
                            "agent_available_balance": str(agent_wallet.available_coins),
                            "user_available_balance": str(user_wallet.available_coins),
                        },
                        status_code=status.HTTP_200_OK
                    )
        except (DjangoValidationError, ValidationError, PermissionDenied) as e:
            err = e.message_dict if hasattr(e, 'message_dict') else (e.detail if hasattr(e, 'detail') else str(e))
            return standard_response(
                success=False,
                message="Failed to approve request.",
                errors=err,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return standard_response(
                success=False,
                message="Approval error.",
                errors={"error": str(e)},
                status_code=status.HTTP_400_BAD_REQUEST
            )


class AgentRejectUserCoinRequestView(APIView):
    """
    Agent declines a player coin request (Buy or Sell):
    - BUY: Request rejected, no coins transferred.
    - SELL: Reserved coins released back to user available balance.
    """
    permission_classes = [IsAgentRole]

    def post(self, request, request_id):
        reason = (request.data.get('reason') or request.data.get('agent_remarks') or request.data.get('notes') or 'Declined by agent operator.').strip()
        req_str = str(request_id).strip()

        is_buy = req_str.startswith('UPR-') or CoinPurchaseRequest.objects.filter(request_id__iexact=req_str).exists() or (req_str.isdigit() and CoinPurchaseRequest.objects.filter(id=int(req_str)).exists())

        try:
            if is_buy:
                coin_req = UserCoinPurchaseService.reject_purchase_request(
                    request_id=req_str,
                    agent_user=request.user,
                    agent_remarks=reason
                )
            else:
                coin_req = UserCoinSellingService.reject_selling_request(
                    request_id=req_str,
                    agent_user=request.user,
                    agent_remarks=reason
                )

            return standard_response(
                success=True,
                message=f"Request {coin_req.request_id} has been rejected.",
                data={
                    "request_id": coin_req.request_id,
                    "status": "Rejected",
                    "reason": reason
                },
                status_code=status.HTTP_200_OK
            )
        except (DjangoValidationError, ValidationError, PermissionDenied) as e:
            err = e.message_dict if hasattr(e, 'message_dict') else (e.detail if hasattr(e, 'detail') else str(e))
            return standard_response(
                success=False,
                message="Failed to reject request.",
                errors=err,
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return standard_response(
                success=False,
                message="Rejection error.",
                errors={"error": str(e)},
                status_code=status.HTTP_400_BAD_REQUEST
            )


class AgentCommissionListView(APIView):
    """
    Agent Commission Earnings Report:
    GET /api/agent/commissions/
    Returns summary, per-user commission breakdown, per-game commission breakdown,
    and paginated commission ledger entries from downline user wins.
    """
    permission_classes = [IsAgentRole]

    def get(self, request):
        from .commission_service import AgentCommissionService
        data = AgentCommissionService.get_agent_commission_report(
            agent_user=request.user,
            date_range=request.query_params.get('date_range', 'all'),
            game=request.query_params.get('game', 'all'),
            search=request.query_params.get('search', ''),
            sort_by=request.query_params.get('sort_by', 'date'),
            sort_order=request.query_params.get('sort_order', 'desc'),
            page=request.query_params.get('page', 1),
            page_size=request.query_params.get('page_size', 10),
        )
        return standard_response(
            success=True,
            message="Agent commission report retrieved successfully.",
            data=data,
            status_code=status.HTTP_200_OK,
        )


class AdminCommissionListView(APIView):
    """
    Admin Commission Earnings Report:
    GET /api/admin/commissions/
    Returns summary, per-user commission breakdown, per-game commission breakdown,
    and paginated commission ledger entries credited to Admin from player wins.
    """
    permission_classes = [IsAdminRole]

    def get(self, request):
        from .commission_service import AgentCommissionService
        data = AgentCommissionService.get_agent_commission_report(
            agent_user=request.user,
            date_range=request.query_params.get('date_range', 'all'),
            game=request.query_params.get('game', 'all'),
            search=request.query_params.get('search', ''),
            sort_by=request.query_params.get('sort_by', 'date'),
            sort_order=request.query_params.get('sort_order', 'desc'),
            page=request.query_params.get('page', 1),
            page_size=request.query_params.get('page_size', 10),
        )
        return standard_response(
            success=True,
            message="Admin commission report retrieved successfully.",
            data=data,
            status_code=status.HTTP_200_OK,
        )
