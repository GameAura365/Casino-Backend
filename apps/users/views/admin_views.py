"""
Admin User & Agent Management Views.
Thin controller layer handling requests and responses for superadmin operations.
"""
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle

from core.utils import standard_response
from core.constants import Role
from core.permissions import IsAdminRole
from apps.users.serializers import (
    LoginSerializer,
    UserListSerializer,
    AgentProfileSerializer,
)
from apps.users.services import AuthService, UserService, AgentService
from apps.users.repositories import UserRepository, AgentRepository


class AdminLoginView(APIView):
    """Admin login endpoint."""
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user, tokens = AuthService.authenticate_credentials(
            username_or_phone=serializer.validated_data['username'],
            password=serializer.validated_data['password'],
            required_role=Role.ADMIN,
        )

        return standard_response(
            data={
                "admin": {
                    "id": user.id,
                    "username": user.username,
                    "role": user.role,
                },
                "tokens": tokens,
            },
            message="Admin login successful",
        )


class AdminUserListView(APIView):
    """List all registered users across the platform."""
    permission_classes = [IsAuthenticated, IsAdminRole]

    def get(self, request):
        users = UserRepository.get_active_players()
        serializer = UserListSerializer(users, many=True)
        return standard_response(data=serializer.data, message="Users retrieved successfully")


class AdminUserToggleStatusView(APIView):
    """Toggle user active status."""
    permission_classes = [IsAuthenticated, IsAdminRole]

    def post(self, request, user_id):
        user = UserRepository.toggle_active_status(user_id)
        return standard_response(
            data={"id": user.id, "is_active": user.is_active},
            message=f"User {'activated' if user.is_active else 'deactivated'} successfully",
        )


class AdminAgentListCreateView(APIView):
    """List and create agent operators."""
    permission_classes = [IsAuthenticated, IsAdminRole]

    def get(self, request):
        agents = AgentRepository.get_all_active()
        serializer = AgentProfileSerializer(agents, many=True)
        return standard_response(data=serializer.data, message="Agents retrieved successfully")

    def post(self, request):
        agent_data = AgentService.create_agent(admin_user=request.user, validated_data=request.data)
        return standard_response(
            data=agent_data,
            message="Agent created successfully",
            status_code=status.HTTP_201_CREATED,
        )


class AdminAgentDetailUpdateView(APIView):
    """Retrieve and update specific agent."""
    permission_classes = [IsAuthenticated, IsAdminRole]

    def get(self, request, agent_id):
        agent = AgentRepository.get_by_id(agent_id)
        profile = AgentRepository.get_by_user(agent) if agent else None
        if not profile:
            from core.exceptions import EntityNotFoundException
            raise EntityNotFoundException(message=f"Agent with id '{agent_id}' not found.")
        return standard_response(data=AgentProfileSerializer(profile).data, message="Agent details retrieved")

    def put(self, request, agent_id):
        agent = AgentService.update_agent(admin_user=request.user, agent_id=agent_id, validated_data=request.data)
        return standard_response(data=AgentProfileSerializer(agent).data, message="Agent updated successfully")


class AdminAgentToggleStatusView(APIView):
    """Toggle agent active/inactive status."""
    permission_classes = [IsAuthenticated, IsAdminRole]

    def post(self, request, agent_id):
        res = AgentService.toggle_status(admin_user=request.user, agent_id=agent_id)
        return standard_response(data=res, message="Agent status toggled successfully")

