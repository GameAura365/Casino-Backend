"""
User Domain Views.
Thin controller layer handling requests and responses for player accounts.
"""
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from core.utils import standard_response
from core.constants import Role
from core.permissions import IsUserRole
from apps.users.serializers import (
    LoginSerializer,
    ChangePasswordSerializer,
    UserProfileSerializer,
    UserListSerializer,
)
from apps.users.services import AuthService, UserService, GameActivityService
from apps.users.repositories import UserRepository


class UserLoginView(APIView):
    """User / Player login endpoint returning JWT tokens."""
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user, tokens = AuthService.authenticate_credentials(
            username_or_phone=serializer.validated_data['username'],
            password=serializer.validated_data['password'],
            required_role=Role.USER,
        )

        return standard_response(
            data={
                "user": UserProfileSerializer(user).data,
                "tokens": tokens,
                "must_change_password": user.must_change_password,
            },
            message="Login successful",
            status_code=status.HTTP_200_OK,
        )


class UserProfileView(APIView):
    """Retrieves and updates authenticated player profile."""
    permission_classes = [IsAuthenticated, IsUserRole]

    def get(self, request):
        serializer = UserProfileSerializer(request.user)
        return standard_response(data=serializer.data, message="Profile retrieved successfully")

    def put(self, request):
        serializer = UserProfileSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        user = UserRepository.update_user(request.user, **serializer.validated_data)
        return standard_response(data=UserProfileSerializer(user).data, message="Profile updated successfully")


class UserChangePasswordView(APIView):
    """Changes player password and clears must_change_password flag."""
    permission_classes = [IsAuthenticated, IsUserRole]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        UserService.change_password(
            user=request.user,
            old_password=serializer.validated_data['old_password'],
            new_password=serializer.validated_data['new_password'],
        )

        return standard_response(data=None, message="Password updated successfully")


class SeamlessUserTokenView(APIView):
    """Issues a fresh token for the authenticated player only (never anonymously)."""
    permission_classes = [IsAuthenticated, IsUserRole]

    def post(self, request):
        identifier = request.data.get('username') or request.data.get('user_id') or request.data.get('phone')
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
            request.user.username, expected_role=Role.USER
        )

        return standard_response(
            data={
                "user": UserProfileSerializer(user).data,
                "tokens": tokens,
            },
            message="Seamless token generated successfully",
        )


class UserGameActivityView(APIView):
    """Retrieves unified game activity, stakes paid, wins, and losses for the player.

    The activity owner is derived from the JWT. Staff/admin callers may look up
    another account via `user_id`; regular callers can only read their own data.
    Query-string username/mobile resolution was removed (anonymous IDOR).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from django.contrib.auth import get_user_model

        UserModel = get_user_model()
        user = request.user
        requested_user_id = str(request.query_params.get('user_id') or '').strip()
        can_lookup_other = (
            getattr(user, 'is_staff', False)
            or getattr(user, 'is_superuser', False)
            or getattr(user, 'is_admin_role', False)
            or getattr(user, 'is_manager_role', False)
        )
        if requested_user_id and can_lookup_other:
            if not requested_user_id.isdigit():
                return standard_response(
                    success=False,
                    message="Requested user does not exist.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            user = UserModel.objects.filter(id=int(requested_user_id)).first()
            if user is None:
                return standard_response(
                    success=False,
                    message="Requested user does not exist.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )

        game_filter = request.query_params.get('game', 'all')
        status_filter = request.query_params.get('status', 'all')
        try:
            limit = min(int(request.query_params.get('limit', 100)), 500)
        except (TypeError, ValueError):
            limit = 100

        data = GameActivityService.get_user_game_activity(
            user=user,
            game_filter=game_filter,
            status_filter=status_filter,
            limit=limit,
        )
        return standard_response(
            data=data,
            message="Game activity and bet history retrieved successfully",
            status_code=status.HTTP_200_OK,
        )

