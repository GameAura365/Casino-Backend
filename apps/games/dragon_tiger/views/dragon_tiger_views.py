"""
Dragon Tiger API Views.
Strictly handles HTTP request parsing, authentication enforcement,
delegation to Service Layer, and standardized JSON response returning.
No database queries or business rules reside here.
"""
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from core.utils.responses import standard_response
from core.exceptions import EntityNotFoundException, ValidationException, InsufficientBalanceException
from apps.games.dragon_tiger.serializers import (
    EnterRoomRequestSerializer,
    PlaceBetRequestSerializer,
    ConfirmBetRequestSerializer,
    UpdateBetRequestSerializer,
    DealRequestSerializer,
    BetHistorySerializer,
)
from apps.games.dragon_tiger.services import (
    DragonTigerRoomService,
    DragonTigerBetService,
    DragonTigerSettlementService,
    DragonTigerSyncService,
)
from apps.games.dragon_tiger.repositories import (
    DragonTigerRoundRepository,
    DragonTigerBetRepository,
)


class DragonTigerEnterRoomView(APIView):
    """
    POST /api/v1/dragon-tiger/enter-room/
    User enters room; returns current betting window, room parameters, and active round.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = EnterRoomRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = DragonTigerRoomService.enter_room(
            user=request.user,
            room_id=serializer.validated_data.get('room_id')
        )
        return standard_response(
            data=data,
            message="Entered Dragon Tiger room successfully.",
            status_code=status.HTTP_200_OK
        )


class DragonTigerPlaceBetView(APIView):
    """
    POST /api/v1/dragon-tiger/place-bet/
    Validates bet parameters and returns confirmation preview.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = PlaceBetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = DragonTigerBetService.place_bet(
            user=request.user,
            room_id=serializer.validated_data['room_id'],
            round_id=serializer.validated_data['round_id'],
            selection=serializer.validated_data['selection'],
            bet_amount=serializer.validated_data['bet_amount']
        )
        return standard_response(
            data=data,
            message="Bet validated. Ready for confirmation.",
            status_code=status.HTTP_200_OK
        )


class DragonTigerConfirmBetView(APIView):
    """
    POST /api/v1/dragon-tiger/confirm-bet/
    Atomically debits wallet and places the live bet.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ConfirmBetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = DragonTigerBetService.confirm_bet(
            user=request.user,
            room_id=serializer.validated_data['room_id'],
            round_id=serializer.validated_data['round_id'],
            selection=serializer.validated_data['selection'],
            bet_amount=serializer.validated_data['bet_amount'],
            client_request_id=serializer.validated_data.get('client_request_id', ''),
        )
        return standard_response(
            data=data,
            message="Bet confirmed successfully.",
            status_code=status.HTTP_201_CREATED
        )


class DragonTigerUpdateBetView(APIView):
    """
    POST /api/v1/dragon-tiger/update-bet/
    Updates or adds a bet amount during the open 20s betting window.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = UpdateBetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = DragonTigerBetService.update_bet(
            user=request.user,
            room_id=serializer.validated_data['room_id'],
            round_id=serializer.validated_data['round_id'],
            selection=serializer.validated_data['selection'],
            bet_amount=serializer.validated_data['bet_amount'],
        )
        return standard_response(
            data=data,
            message="Bet updated successfully.",
            status_code=status.HTTP_200_OK,
        )


class DragonTigerDealView(APIView):
    """
    POST /api/v1/dragon-tiger/deal/
    Triggers card deal, round settlement, payout calculation, and wallet credit.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = DealRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = DragonTigerSettlementService.settle_current_round(
            room_id=serializer.validated_data['room_id'],
            round_id=serializer.validated_data['round_id'],
            user=request.user
        )
        return standard_response(
            data=data,
            message="Round deal and settlement completed.",
            status_code=status.HTTP_200_OK
        )


class DragonTigerResultView(APIView):
    """
    GET /api/v1/dragon-tiger/result/<int:round_id>/
    Fetches round outcome, dealt cards, and player bets for the specified round.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, round_id: int):
        from apps.games.services.live_round_service import LiveRoundService
        LiveRoundService.settle_if_due('DRAGON_TIGER')

        round_obj = DragonTigerRoundRepository.get_by_id(round_id)
        if not round_obj:
            raise EntityNotFoundException(message=f"Round #{round_id} not found.")

        bets = DragonTigerBetRepository.get_user_bets_for_round(user=request.user, round_obj=round_obj)
        bets_data = [
            {
                "bet_id": b.id,
                "selection": b.selection,
                "amount": float(b.amount),
                "payout": float(b.payout),
                "win_status": b.win_status
            }
            for b in bets
        ]

        lr = round_obj.live_round if round_obj.live_round_id else None
        timer = round_obj.get_timer_state()
        data = {
            "round_id": round_obj.id,
            "round_number": round_obj.round_number,
            "live_round_id": lr.round_id if lr else None,
            "room_id": round_obj.room_id,
            "status": round_obj.status,
            "result": round_obj.result,
            "winning_side": (lr.winning_side if lr and lr.winning_side else round_obj.result) if round_obj.result != 'PENDING' else None,
            "dragon_card": round_obj.dragon_card,
            "tiger_card": round_obj.tiger_card,
            "sequence_outcome": round_obj.sequence_outcome,
            "remaining_time": timer.get('declaration_remaining_seconds', 0),
            "declaration_remaining_seconds": timer.get('declaration_remaining_seconds', 0),
            "started_at": round_obj.started_at,
            "completed_at": round_obj.completed_at,
            "user_bets": bets_data
        }
        return standard_response(
            data=data,
            message="Round result retrieved.",
            status_code=status.HTTP_200_OK
        )


class DragonTigerHistoryView(APIView):
    """
    GET /api/v1/dragon-tiger/history/
    Retrieves user's bet history across Dragon Tiger rounds.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        bets = DragonTigerBetRepository.get_user_history(user=request.user, limit=50)
        serializer = BetHistorySerializer(bets, many=True)
        return standard_response(
            data={"history": serializer.data, "count": len(serializer.data)},
            message="User Dragon Tiger history retrieved.",
            status_code=status.HTTP_200_OK
        )


class DragonTigerLeaderboardView(APIView):
    """
    GET /api/v1/dragon-tiger/leaderboard/
    Retrieves top winning players in Dragon Tiger.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        winners = DragonTigerBetRepository.get_top_winners(limit=10)
        formatted = [
            {
                "rank": idx + 1,
                "user_id": w["user__id"],
                "username": w["user__username"],
                "total_winnings": float(w["total_winnings"] or 0),
                "total_bets": w["total_bets"]
            }
            for idx, w in enumerate(winners)
        ]
        return standard_response(
            data={"leaderboard": formatted},
            message="Dragon Tiger leaderboard retrieved.",
            status_code=status.HTTP_200_OK
        )


class DragonTigerRoomListView(APIView):
    """
    GET /api/v1/dragon-tiger/rooms/
    Lists active Dragon Tiger rooms (creating a default room if none exist).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.games.dragon_tiger.models import DragonTigerRoom
        from apps.games.dragon_tiger.constants import DragonTigerRoomStatus

        if not DragonTigerRoom.objects.filter(status=DragonTigerRoomStatus.ACTIVE).exists():
            DragonTigerRoom.objects.create(room_name='Dragon Tiger Classic', status=DragonTigerRoomStatus.ACTIVE)
        rooms = DragonTigerRoom.objects.filter(status=DragonTigerRoomStatus.ACTIVE).order_by('id')
        data = [
            {
                "id": r.id,
                "room_name": r.room_name,
                "min_bet": float(r.min_bet),
                "max_bet": float(r.max_bet),
                "status": r.status,
            }
            for r in rooms
        ]
        return standard_response(
            data={"rooms": data, "count": len(data)},
            message="Active Dragon Tiger rooms retrieved successfully.",
            status_code=status.HTTP_200_OK,
        )


class DragonTigerLeaveRoomView(APIView):
    """
    POST /api/v1/dragon-tiger/leave-room/
    Leaves the specified Dragon Tiger room.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        room_id = request.data.get('room_id')
        return standard_response(
            data={"room_id": room_id, "left": True},
            message="Left Dragon Tiger room successfully.",
            status_code=status.HTTP_200_OK,
        )


class DragonTigerDealNowView(APIView):
    """
    POST /api/v1/dragon-tiger/deal-now/
    Triggers the authoritative 2-second Deal Now countdown followed by the 18-second game timer.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = DealRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = DragonTigerSyncService.trigger_deal_now(
            room_id=serializer.validated_data['room_id'],
            round_id=serializer.validated_data['round_id'],
            user=request.user,
        )
        return standard_response(
            data=data,
            message="Deal Now countdown started.",
            status_code=status.HTTP_200_OK,
        )


class DragonTigerLiveStateView(APIView):
    """
    GET /api/v1/dragon-tiger/state/?room_id=&round_id=
    Returns the authoritative round snapshot for reconnection / page refresh recovery.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        room_id = request.query_params.get('room_id')
        round_id = request.query_params.get('round_id')
        data = DragonTigerSyncService.get_live_state(
            room_id=int(room_id) if room_id else None,
            round_id=int(round_id) if round_id else None,
        )
        return standard_response(
            data=data,
            message="Live Dragon Tiger state retrieved successfully.",
            status_code=status.HTTP_200_OK,
        )

