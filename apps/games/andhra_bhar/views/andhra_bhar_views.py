"""
Andhra Bhar API Views.
Handles game creation, status query, result declaration, and player history.
"""
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from rest_framework.response import Response
from core.utils.responses import standard_response
from ..serializers.andhra_bhar_serializers import (
    CreateGameRequestSerializer,
    UpdateGameBetSerializer,
    GameHistorySerializer,
)
from ..services.andhra_bhar_service import AndhraBharService
from ..repositories.andhra_bhar_repository import AndhraBharRepository


class CreateGameView(APIView):
    """
    POST /api/game/create & POST /api/v1/andhra-bhar/create/
    Creates a new game round, deducts bet amount from wallet, starts timer.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = CreateGameRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = AndhraBharService.create_game(
            user=request.user,
            selection=serializer.validated_data['selection'],
            bet_amount=serializer.validated_data['resolved_bet_amount'],
            countdown=serializer.validated_data.get('countdown', 10)
        )

        # Returns uniform envelope containing the requested fields
        return Response({
            "success": True,
            "message": "Game round started successfully.",
            "gameId": data["gameId"],
            "status": data["status"],
            "countdown": data["countdown"],
            "data": data
        }, status=status.HTTP_201_CREATED)


class UpdateGameBetView(APIView):
    """
    POST /api/game/<str:game_id>/update-bet/ & /api/v1/andhra-bhar/<str:game_id>/update-bet/
    Updates selection and/or bet amount during the open 20s betting window.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, game_id: str):
        serializer = UpdateGameBetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = AndhraBharService.update_bet(
            user=request.user,
            game_id=game_id,
            selection=serializer.validated_data['selection'],
            bet_amount=serializer.validated_data['resolved_bet_amount'],
        )
        return Response({
            "success": True,
            "message": "Bet updated successfully.",
            "gameId": data["gameId"],
            "status": data["status"],
            "countdown": data["countdown"],
            "data": data,
        }, status=status.HTTP_200_OK)


class GameStatusView(APIView):
    """
    GET /api/game/<str:game_id>/ & GET /api/v1/andhra-bhar/<str:game_id>/status/
    Fetches remaining countdown time and game status.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, game_id: str):
        data = AndhraBharService.get_game_status(game_id=game_id, user=request.user)

        return Response({
            "success": True,
            "message": "Game status retrieved successfully.",
            "gameId": data["gameId"],
            "remainingTime": data["remainingTime"],
            "status": data["status"],
            "data": data
        }, status=status.HTTP_200_OK)


class GameResultView(APIView):
    """
    POST /api/game/<str:game_id>/result/ is the state-changing result endpoint.
    GET remains as a backwards-compatible settlement alias for existing clients.
    Declares outcome upon countdown completion, calculates winnings, credits wallet.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, game_id: str):
        data = AndhraBharService.declare_result(game_id=game_id, user=request.user)

        return Response({
            "success": True,
            "message": "Game result declared successfully.",
            "gameId": data["gameId"],
            "selection": data["selection"],
            "result": data["result"],
            "status": data["status"],
            "betAmount": data["betAmount"],
            "winAmount": data["winAmount"],
            "winningSide": data.get("winningSide"),
            "data": data
        }, status=status.HTTP_200_OK)

    def post(self, request, game_id: str):
        return self.get(request, game_id)


class GameHistoryView(APIView):
    """
    GET /api/v1/andhra-bhar/history/
    Retrieves user's previous Andhra Bhar rounds.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rounds = AndhraBharRepository.get_user_history(user=request.user, limit=50)
        serializer = GameHistorySerializer(rounds, many=True)
        return standard_response(
            data=serializer.data,
            message="User game history retrieved successfully.",
            status_code=status.HTTP_200_OK
        )


class AndhraBharRoomListView(APIView):
    """
    GET /api/v1/andhra-bhar/rooms/ & GET /api/game/rooms/
    Returns active Andar Bahar table configuration and active round count.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.games.models import Game
        from ..models import AndhraBharGameRound

        game = Game.objects.filter(slug__in=['andhra_bhar', 'andhar-bahar', 'andar-bahar', 'andhra-bhar']).first()
        active_rounds = AndhraBharGameRound.objects.filter(game_status='ACTIVE').count()
        room = {
            "id": game.id if game else 1,
            "name": game.title if game else "Andar Bahar Classic Table",
            "min_bet": float(game.min_entry_coins) if game else 10.0,
            "max_bet": float(game.max_entry_coins) if game else 50000.0,
            "is_active": game.is_active if game else True,
            "active_rounds": active_rounds,
        }
        return standard_response(
            data={"rooms": [room], "count": 1},
            message="Active Andar Bahar rooms retrieved successfully.",
            status_code=status.HTTP_200_OK,
        )

