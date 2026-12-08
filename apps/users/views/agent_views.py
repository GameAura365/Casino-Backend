"""
Agent Domain Views.
Thin controller layer handling requests and responses for agent operations and downline management.
"""
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from core.utils import standard_response
from core.constants import Role
from core.permissions import IsAgentRole
from apps.users.serializers import (
    LoginSerializer,
    ChangePasswordSerializer,
    AgentProfileSerializer,
    UserListSerializer,
)
from apps.users.services import AuthService, UserService, AgentService
from apps.users.repositories import AgentRepository, UserRepository


class AgentAuthLoginView(APIView):
    """Agent login endpoint returning JWT tokens."""
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user, tokens = AuthService.authenticate_credentials(
            username_or_phone=serializer.validated_data['username'],
            password=serializer.validated_data['password'],
            required_role=Role.AGENT,
        )

        agent_profile = AgentRepository.get_by_user(user)
        return standard_response(
            data={
                "agent": AgentProfileSerializer(agent_profile).data if agent_profile else None,
                "user": {
                    "id": user.id,
                    "username": user.username,
                    "name": user.name,
                    "role": user.role,
                },
                "tokens": tokens,
                "must_change_password": user.must_change_password,
            },
            message="Agent login successful",
            status_code=status.HTTP_200_OK,
        )


class AgentSelfProfileView(APIView):
    """Retrieves profile of the authenticated agent."""
    permission_classes = [IsAuthenticated, IsAgentRole]

    def get(self, request):
        profile = AgentRepository.get_by_user(request.user)
        return standard_response(
            data=AgentProfileSerializer(profile).data if profile else {},
            message="Agent profile retrieved successfully",
        )


class AgentAuthChangePasswordView(APIView):
    """Changes agent password and clears must_change_password flag."""
    permission_classes = [IsAuthenticated, IsAgentRole]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        UserService.change_password(
            user=request.user,
            old_password=serializer.validated_data['old_password'],
            new_password=serializer.validated_data['new_password'],
        )

        return standard_response(data=None, message="Agent password updated successfully")


class AgentUserListCreateView(APIView):
    """Allows an agent to list their downline players and register new players."""
    permission_classes = [IsAuthenticated, IsAgentRole]

    def get(self, request):
        players = UserRepository.get_users_by_agent(request.user)
        serializer = UserListSerializer(players, many=True)
        return standard_response(data=serializer.data, message="Downline players retrieved successfully")

    def post(self, request):
        user, wallet = UserService.register_player_by_agent(
            agent_user=request.user,
            validated_data=request.data,
        )
        return standard_response(
            data={
                "user": UserListSerializer(user).data,
                "wallet": {
                    "balance": str(wallet.balance) if hasattr(wallet, 'balance') else "0",
                },
            },
            message="Player registered successfully",
            status_code=status.HTTP_201_CREATED,
        )


class AgentUserDetailUpdateView(APIView):
    """Allows an agent to view and update specific player in downline."""
    permission_classes = [IsAuthenticated, IsAgentRole]

    def get(self, request, user_id):
        player = UserRepository.get_by_id(user_id)
        return standard_response(data=UserListSerializer(player).data, message="Player details retrieved")


class AgentUserToggleStatusView(APIView):
    """Allows an agent to activate/deactivate a downline player."""
    permission_classes = [IsAuthenticated, IsAgentRole]

    def post(self, request, user_id):
        user = UserRepository.toggle_active_status(user_id)
        return standard_response(
            data={"is_active": user.is_active},
            message=f"Player {'activated' if user.is_active else 'deactivated'} successfully",
        )


class SeamlessAgentTokenView(APIView):
    """Issues a fresh token for the authenticated agent only (never anonymously)."""
    permission_classes = [IsAuthenticated, IsAgentRole]

    def post(self, request):
        identifier = request.data.get('username') or request.data.get('agent_id') or request.data.get('phone')
        if identifier is not None:
            identifier = str(identifier).strip().lower()
            own_identifiers = {
                str(request.user.username).strip().lower(),
                str(request.user.phone).strip().lower(),
                str(request.user.id),
            }
            if identifier not in own_identifiers:
                return standard_response(
                    success=False,
                    message="You can only request a token for your own account.",
                    status_code=status.HTTP_403_FORBIDDEN,
                )

        user, tokens = AuthService.generate_seamless_token(
            request.user.username, expected_role=Role.AGENT
        )

        agent_profile = AgentRepository.get_by_user(user)
        return standard_response(
            data={
                "agent": AgentProfileSerializer(agent_profile).data if agent_profile else None,
                "tokens": tokens,
            },
            message="Seamless agent token generated successfully",
        )

