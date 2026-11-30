"""
Public Game Catalog Views.
Thin controller layer handling requests and responses for players browsing games.
"""
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny
from core.utils import standard_response
from apps.games.serializers import GameListSerializer, GameDetailSerializer
from apps.games.services import GameService


class PublicGameListView(APIView):
    """Public game catalog endpoint."""
    permission_classes = [AllowAny]

    def get(self, request):
        game_type = request.query_params.get('game_type')
        search_query = request.query_params.get('search')
        include_inactive = request.query_params.get('include_inactive', '').lower() in ('true', '1')
        if include_inactive:
            games = GameService.get_all_games(game_type=game_type, search_query=search_query)
        else:
            games = GameService.get_active_games(game_type=game_type, search_query=search_query)
        serializer = GameListSerializer(games, many=True)
        return standard_response(data=serializer.data, message="Active games retrieved successfully")


class PublicGameDetailView(APIView):
    """Public game details view."""
    permission_classes = [AllowAny]

    def get(self, request, game_id_or_slug):
        game = GameService.get_game_by_id_or_slug(game_id_or_slug)
        serializer = GameDetailSerializer(game)
        return standard_response(data=serializer.data, message="Game details retrieved successfully")

