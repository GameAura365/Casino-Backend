"""
Admin Game Configuration Views.
Thin controller layer for game operations.
"""
from rest_framework import status
from rest_framework.views import APIView
from apps.accounts.permissions import IsAdminOrManagerRole
from core.utils import standard_response
from apps.games.serializers import (
    GameDetailSerializer,
    GameListSerializer,
    GameCreateSerializer,
    GameUpdateSerializer,
    GameStatusToggleSerializer,
)
from apps.games.services import GameService


class AdminGameListCreateView(APIView):
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        status_filter = request.query_params.get('status')
        game_type = request.query_params.get('game_type')
        search_query = request.query_params.get('search')
        is_active_param = request.query_params.get('is_active')
        is_active = is_active_param.lower() in ('true', '1') if is_active_param else None

        games = GameService.get_all_games(
            status_filter=status_filter,
            game_type=game_type,
            search_query=search_query,
            is_active=is_active,
        )
        serializer = GameListSerializer(games, many=True)
        return standard_response(data=serializer.data, message="Games retrieved successfully")

    def post(self, request):
        serializer = GameCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        game = GameService.create_game(serializer.validated_data)
        return standard_response(data=GameDetailSerializer(game).data, message="Game created successfully", status_code=status.HTTP_201_CREATED)


class AdminGameDetailView(APIView):
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request, game_id_or_slug):
        game = GameService.get_game_by_id_or_slug(game_id_or_slug)
        return standard_response(data=GameDetailSerializer(game).data, message="Game retrieved")

    def put(self, request, game_id_or_slug):
        game = GameService.get_game_by_id_or_slug(game_id_or_slug)
        payload = request.data.copy() if hasattr(request.data, 'copy') else dict(request.data)
        if 'min_bet' in payload and 'min_entry_coins' not in payload:
            payload['min_entry_coins'] = payload['min_bet']
        if 'max_bet' in payload and 'max_entry_coins' not in payload:
            payload['max_entry_coins'] = payload['max_bet']
        if 'minLimit' in payload and 'min_entry_coins' not in payload:
            payload['min_entry_coins'] = payload['minLimit']
        if 'maxLimit' in payload and 'max_entry_coins' not in payload:
            payload['max_entry_coins'] = payload['maxLimit']
        if 'status' in payload and isinstance(payload['status'], str):
            payload['status'] = payload['status'].strip().upper()
            if 'is_active' not in payload:
                payload['is_active'] = (payload['status'] == 'ACTIVE')
        serializer = GameUpdateSerializer(game, data=payload, partial=True)
        serializer.is_valid(raise_exception=True)
        game = GameService.update_game(game, serializer.validated_data)
        return standard_response(data=GameDetailSerializer(game).data, message="Game updated successfully")

    def patch(self, request, game_id_or_slug):
        return self.put(request, game_id_or_slug)


class AdminGameToggleStatusView(APIView):
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request, game_id_or_slug):
        game = GameService.get_game_by_id_or_slug(game_id_or_slug)
        serializer = GameStatusToggleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        game = GameService.toggle_game_status(
            game=game,
            new_status=serializer.validated_data.get('status'),
            is_active=serializer.validated_data.get('is_active'),
        )
        return standard_response(
            data={"id": game.id, "status": game.status, "is_active": game.is_active},
            message=f"Game status updated to '{game.status}'",
        )

