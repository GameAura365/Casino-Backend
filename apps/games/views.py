"""
Views for Game Management and Admin Game Configuration APIs.
Enforces strict administrator role-based permissions on all mutation and configuration endpoints.
"""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from rest_framework import permissions, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Game
from .services import GameManagementService
from .serializers import (
    GameDetailSerializer,
    GameListSerializer,
    GameCreateSerializer,
    GameUpdateSerializer,
    GameEntryLimitsConfigSerializer,
    GameRulesAndPlayersConfigSerializer,
    GameStatusToggleSerializer,
)
from apps.accounts.permissions import IsAdminRole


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


class StandardResultsSetPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100


# ============================================================================
# Admin Game Management APIs (Strictly Restricted to IsAdminRole)
# ============================================================================

class AdminGameListCreateView(APIView):
    """
    5. View All Games (Admin Console):
    - GET: List all games with administrative filters (?status=, ?game_type=, ?search=, ?is_active=).
    - POST: Create a new game configuration with entry limits and rules.
    """
    permission_classes = [IsAdminRole]

    def get(self, request):
        status_filter = request.query_params.get('status')
        game_type = request.query_params.get('game_type')
        search_query = request.query_params.get('search')
        is_active_param = request.query_params.get('is_active')

        is_active = None
        if is_active_param is not None:
            is_active = is_active_param.lower() in ('true', '1', 'yes')

        queryset = GameManagementService.get_all_games(
            status_filter=status_filter,
            game_type=game_type,
            search_query=search_query,
            is_active=is_active
        )

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(queryset, request)
        serializer = GameListSerializer(page, many=True)

        return standard_response(
            success=True,
            message="Games list retrieved successfully.",
            data={
                "count": paginator.page.paginator.count,
                "total_pages": paginator.page.paginator.num_pages,
                "current_page": paginator.page.number,
                "results": serializer.data
            },
            status_code=status.HTTP_200_OK
        )

    def post(self, request):
        serializer = GameCreateSerializer(data=request.data)
        if serializer.is_valid():
            try:
                game = GameManagementService.create_game(serializer.validated_data)
                return standard_response(
                    success=True,
                    message=f"Game '{game.title}' created successfully.",
                    data=GameDetailSerializer(game).data,
                    status_code=status.HTTP_201_CREATED
                )
            except DjangoValidationError as e:
                err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
                return standard_response(
                    success=False,
                    message="Game creation failed validation.",
                    errors=err_payload,
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid game creation payload.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class AdminGameDetailView(APIView):
    """
    1. Select Game / Manage Game (Admin Console):
    - GET: Select and view complete game details and configurations by ID or slug.
    - PUT / PATCH: Update game configuration attributes.
    - DELETE: Deactivate or delete game.
    """
    permission_classes = [IsAdminRole]

    def _get_game(self, game_id_or_slug):
        try:
            return GameManagementService.get_game_by_id_or_slug(game_id_or_slug)
        except DjangoValidationError as e:
            return None

    def get(self, request, game_id_or_slug):
        game = self._get_game(game_id_or_slug)
        if not game:
            return standard_response(
                success=False,
                message=f"Game '{game_id_or_slug}' not found.",
                status_code=status.HTTP_404_NOT_FOUND
            )

        serializer = GameDetailSerializer(game)
        return standard_response(
            success=True,
            message=f"Game '{game.title}' details retrieved.",
            data=serializer.data,
            status_code=status.HTTP_200_OK
        )

    def put(self, request, game_id_or_slug):
        return self.patch(request, game_id_or_slug)

    def patch(self, request, game_id_or_slug):
        game = self._get_game(game_id_or_slug)
        if not game:
            return standard_response(
                success=False,
                message=f"Game '{game_id_or_slug}' not found.",
                status_code=status.HTTP_404_NOT_FOUND
            )

        serializer = GameUpdateSerializer(game, data=request.data, partial=True)
        if serializer.is_valid():
            try:
                updated_game = GameManagementService.update_game(game, serializer.validated_data)
                return standard_response(
                    success=True,
                    message=f"Game '{updated_game.title}' updated successfully.",
                    data=GameDetailSerializer(updated_game).data,
                    status_code=status.HTTP_200_OK
                )
            except DjangoValidationError as e:
                err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
                return standard_response(
                    success=False,
                    message="Game update failed validation.",
                    errors=err_payload,
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid game update payload.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )

    def delete(self, request, game_id_or_slug):
        game = self._get_game(game_id_or_slug)
        if not game:
            return standard_response(
                success=False,
                message=f"Game '{game_id_or_slug}' not found.",
                status_code=status.HTTP_404_NOT_FOUND
            )

        # Check if rooms exist for this game
        if game.rooms.exists():
            # Soft deactivation to preserve foreign key integrity
            game.is_active = False
            game.status = Game.Status.INACTIVE
            game.save(update_fields=['is_active', 'status', 'updated_at'])
            return standard_response(
                success=True,
                message=f"Game '{game.title}' has existing rooms. Game was deactivated instead of deleted.",
                data=GameDetailSerializer(game).data,
                status_code=status.HTTP_200_OK
            )

        title = game.title
        game.delete()
        return standard_response(
            success=True,
            message=f"Game '{title}' deleted successfully.",
            status_code=status.HTTP_200_OK
        )


class AdminGameConfigureEntryLimitsView(APIView):
    """
    6. Configure Game Entry Coin Limits:
    Admin endpoint dedicated to configuring minimum and maximum coin stakes,
    platform commission (rake) percentage, and quick-select stake presets.
    """
    permission_classes = [IsAdminRole]

    def patch(self, request, game_id_or_slug):
        return self.post(request, game_id_or_slug)

    def post(self, request, game_id_or_slug):
        try:
            game = GameManagementService.get_game_by_id_or_slug(game_id_or_slug)
        except DjangoValidationError:
            return standard_response(
                success=False,
                message=f"Game '{game_id_or_slug}' not found.",
                status_code=status.HTTP_404_NOT_FOUND
            )

        serializer = GameEntryLimitsConfigSerializer(data=request.data)
        if serializer.is_valid():
            vdata = serializer.validated_data
            try:
                updated_game = GameManagementService.configure_entry_limits(
                    game=game,
                    min_entry_coins=vdata['min_entry_coins'],
                    max_entry_coins=vdata['max_entry_coins'],
                    platform_fee_percent=vdata.get('platform_fee_percent'),
                    preset_entry_stakes=vdata.get('preset_entry_stakes')
                )
                return standard_response(
                    success=True,
                    message=f"Entry coin limits for '{updated_game.title}' configured successfully.",
                    data={
                        "game_id": updated_game.id,
                        "title": updated_game.title,
                        "min_entry_coins": str(updated_game.min_entry_coins),
                        "max_entry_coins": str(updated_game.max_entry_coins),
                        "platform_fee_percent": str(updated_game.platform_fee_percent),
                        "preset_entry_stakes": updated_game.preset_entry_stakes,
                        "updated_at": updated_game.updated_at
                    },
                    status_code=status.HTTP_200_OK
                )
            except DjangoValidationError as e:
                err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
                return standard_response(
                    success=False,
                    message="Configuration failed validation.",
                    errors=err_payload,
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid entry limits configuration payload.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class AdminGameConfigureRulesView(APIView):
    """
    7. Configure Game Rules and Supported Player Counts:
    Admin endpoint dedicated to setting minimum/maximum players, allowed room counts,
    and gameplay rules text or structured engine configurations.
    """
    permission_classes = [IsAdminRole]

    def patch(self, request, game_id_or_slug):
        return self.post(request, game_id_or_slug)

    def post(self, request, game_id_or_slug):
        try:
            game = GameManagementService.get_game_by_id_or_slug(game_id_or_slug)
        except DjangoValidationError:
            return standard_response(
                success=False,
                message=f"Game '{game_id_or_slug}' not found.",
                status_code=status.HTTP_404_NOT_FOUND
            )

        serializer = GameRulesAndPlayersConfigSerializer(data=request.data)
        if serializer.is_valid():
            vdata = serializer.validated_data
            try:
                updated_game = GameManagementService.configure_rules_and_players(
                    game=game,
                    min_players=vdata['min_players'],
                    max_players=vdata['max_players'],
                    supported_player_counts=vdata.get('supported_player_counts'),
                    rules_text=vdata.get('rules_text'),
                    rules_config=vdata.get('rules_config')
                )
                return standard_response(
                    success=True,
                    message=f"Rules and player counts for '{updated_game.title}' configured successfully.",
                    data={
                        "game_id": updated_game.id,
                        "title": updated_game.title,
                        "min_players": updated_game.min_players,
                        "max_players": updated_game.max_players,
                        "supported_player_counts": updated_game.supported_player_counts,
                        "rules_text": updated_game.rules_text,
                        "rules_config": updated_game.rules_config,
                        "updated_at": updated_game.updated_at
                    },
                    status_code=status.HTTP_200_OK
                )
            except DjangoValidationError as e:
                err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
                return standard_response(
                    success=False,
                    message="Configuration failed validation.",
                    errors=err_payload,
                    status_code=status.HTTP_400_BAD_REQUEST
                )

        return standard_response(
            success=False,
            message="Invalid rules and players configuration payload.",
            errors=serializer.errors,
            status_code=status.HTTP_400_BAD_REQUEST
        )


class AdminGameToggleStatusView(APIView):
    """
    Toggle game operational status:
    Set status to ACTIVE, MAINTENANCE, or INACTIVE, and toggle is_active.
    """
    permission_classes = [IsAdminRole]

    def post(self, request, game_id_or_slug):
        try:
            game = GameManagementService.get_game_by_id_or_slug(game_id_or_slug)
        except DjangoValidationError:
            return standard_response(
                success=False,
                message=f"Game '{game_id_or_slug}' not found.",
                status_code=status.HTTP_404_NOT_FOUND
            )

        serializer = GameStatusToggleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        vdata = serializer.validated_data

        try:
            updated_game = GameManagementService.toggle_game_status(
                game=game,
                new_status=vdata.get('status'),
                is_active=vdata.get('is_active')
            )
            return standard_response(
                success=True,
                message=f"Game '{updated_game.title}' status updated to '{updated_game.status}' (is_active={updated_game.is_active}).",
                data={
                    "game_id": updated_game.id,
                    "title": updated_game.title,
                    "status": updated_game.status,
                    "is_active": updated_game.is_active,
                    "is_playable": updated_game.is_playable,
                    "updated_at": updated_game.updated_at
                },
                status_code=status.HTTP_200_OK
            )
        except DjangoValidationError as e:
            err_payload = e.message_dict if hasattr(e, 'message_dict') else str(e)
            return standard_response(
                success=False,
                message="Failed to update game status.",
                errors=err_payload,
                status_code=status.HTTP_400_BAD_REQUEST
            )


# ============================================================================
# Public / Player Facing Game Catalog APIs
# ============================================================================

class PublicGameListView(APIView):
    """
    Public/Player endpoint to browse active playable games in the lobby.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        game_type = request.query_params.get('game_type')
        search_query = request.query_params.get('search')

        queryset = GameManagementService.get_active_games(
            game_type=game_type,
            search_query=search_query
        )

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(queryset, request)
        serializer = GameListSerializer(page, many=True)

        return standard_response(
            success=True,
            message="Active games retrieved.",
            data={
                "count": paginator.page.paginator.count,
                "total_pages": paginator.page.paginator.num_pages,
                "current_page": paginator.page.number,
                "results": serializer.data
            },
            status_code=status.HTTP_200_OK
        )


class PublicGameDetailView(APIView):
    """
    1. Select Game (Public / Player View):
    Allows players to select and view rules and stakes of an active game.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request, game_id_or_slug):
        try:
            game = GameManagementService.get_game_by_id_or_slug(game_id_or_slug)
        except DjangoValidationError:
            return standard_response(
                success=False,
                message=f"Game '{game_id_or_slug}' not found.",
                status_code=status.HTTP_404_NOT_FOUND
            )

        if not game.is_playable:
            return standard_response(
                success=False,
                message=f"Game '{game.title}' is currently unavailable (Status: {game.status}).",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE
            )

        serializer = GameDetailSerializer(game)
        return standard_response(
            success=True,
            message=f"Game '{game.title}' details retrieved.",
            data=serializer.data,
            status_code=status.HTTP_200_OK
        )
