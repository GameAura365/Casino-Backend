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

