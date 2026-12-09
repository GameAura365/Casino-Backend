"""
Lucky 7 API Views.
"""
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated

from core.utils import standard_response
from ..serializers import PlaceBetSerializer
from ..services import Lucky7Service


class PlaceLucky7BetView(APIView):
    """POST /api/lucky7/place-bet/ - Places a Lucky 7 bet and debits wallet."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = PlaceBetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = Lucky7Service.place_bet(
            user=request.user,
            bet_type=serializer.validated_data['bet_type'],
            bet_amount=serializer.validated_data['bet_amount'],
        )
        return standard_response(
            data=data,
            message="Lucky 7 bet placed successfully.",
            status_code=status.HTTP_201_CREATED,
        )


class UpdateLucky7BetView(APIView):
    """POST /api/lucky7/<bet_id>/update-bet/ - Updates a pending bet during the 20s betting window."""
    permission_classes = [IsAuthenticated]

    def post(self, request, bet_id):
        serializer = PlaceBetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = Lucky7Service.update_bet(
            user=request.user,
            bet_id=bet_id,
            bet_type=serializer.validated_data['bet_type'],
            bet_amount=serializer.validated_data['bet_amount'],
        )
        return standard_response(
            data=data,
            message="Lucky 7 bet updated successfully.",
            status_code=status.HTTP_200_OK,
        )


class Lucky7ResultView(APIView):
    """
    POST /api/lucky7/<bet_id>/result/ is the state-changing endpoint.
    GET is kept as a backwards-compatible alias for existing clients/tests;
    both paths apply the same ownership and idempotency rules in the service.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, bet_id):
        data = Lucky7Service.declare_result(user=request.user, bet_id=bet_id)
        return standard_response(
            data=data,
            message="Lucky 7 result declared successfully.",
            status_code=status.HTTP_200_OK,
        )

    def post(self, request, bet_id):
        data = Lucky7Service.declare_result(user=request.user, bet_id=bet_id)
        return standard_response(
            data=data,
            message="Lucky 7 result declared successfully.",
            status_code=status.HTTP_200_OK,
        )


class Lucky7HistoryView(APIView):
    """GET /api/lucky7/history/ - Returns user's Lucky 7 betting history."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            limit = min(int(request.query_params.get('limit', 30)), 100)
        except (TypeError, ValueError):
            limit = 30
        history = Lucky7Service.get_history(user=request.user, limit=limit)
        return standard_response(
            data=history,
            message="Lucky 7 betting history retrieved successfully.",
            status_code=status.HTTP_200_OK,
        )


class Lucky7RoomListView(APIView):
    """GET /api/lucky7/rooms/ & /api/v1/lucky-7/rooms/ - Returns Lucky 7 table configuration."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.games.models import Game
        from ..models import Lucky7Bet

        game = Game.objects.filter(slug__in=['lucky-7', 'lucky_7', 'lucky7']).first()
        pending_count = Lucky7Bet.objects.filter(win_status='PENDING').count()
        room = {
            "id": game.id if game else 1,
            "name": game.title if game else "Lucky 7 Dice Table",
            "min_bet": float(game.min_entry_coins) if game else 10.0,
            "max_bet": float(game.max_entry_coins) if game else 50000.0,
            "is_active": game.is_active if game else True,
            "pending_bets": pending_count,
            "multipliers": {"BELOW_7": 2, "ABOVE_7": 2, "EXACT_7": 5},
        }
        return standard_response(
            data={"rooms": [room], "count": 1},
            message="Active Lucky 7 rooms retrieved successfully.",
            status_code=status.HTTP_200_OK,
        )

