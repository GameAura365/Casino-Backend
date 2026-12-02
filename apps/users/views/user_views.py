"""
User Domain Views.
Thin controller layer handling requests and responses for player accounts.
"""
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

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
    """Retrieves unified game activity, stakes paid, wins, and losses for the player."""
    permission_classes = [AllowAny]

    def get(self, request):
        import re
        from django.contrib.auth import get_user_model
        from django.db.models import Q

        user = request.user if (request.user and request.user.is_authenticated) else None
        if user is None:
            UserModel = get_user_model()
            username = (request.query_params.get('username') or '').strip()
            mobile = re.sub(r'\D', '', (request.query_params.get('mobile_number') or '').strip())
            if username:
                user = UserModel.objects.filter(username__iexact=username).first()
            if user is None and len(mobile) >= 10:
                user = UserModel.objects.filter(phone__endswith=mobile[-10:]).first()
            if user is None:
                return standard_response(
                    success=False,
                    message="Authentication credentials were not provided.",
                    errors={"detail": "Authentication credentials were not provided."},
                    status_code=status.HTTP_401_UNAUTHORIZED,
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

