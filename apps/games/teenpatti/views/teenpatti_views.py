"""
Enterprise Teen Patti API Views.
"""
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated

from core.utils import standard_response
from ..serializers import (
    JoinRoomSerializer,
    PlaceBetSerializer,
    DealSerializer,
    RoundActionSerializer,
    RaiseSerializer,
    SideShowSerializer,
)
from ..services import TeenPattiGameService


def _client_ip(request):
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    return xff.split(',')[0].strip() if xff else request.META.get('REMOTE_ADDR')


class JoinRoomView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = JoinRoomSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = TeenPattiGameService.join_room(
            user=request.user,
            room_id=ser.validated_data.get('room_id'),
            ip_address=_client_ip(request),
        )
        return standard_response(data=data, message="Joined Teen Patti room successfully.", status_code=status.HTTP_200_OK)


class PlaceBetView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = PlaceBetSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = TeenPattiGameService.place_bet(
            user=request.user,
            room_id=ser.validated_data['room_id'],
            round_id=ser.validated_data.get('round_id'),
            amount=ser.validated_data['amount'],
            idempotency_key=ser.validated_data.get('idempotency_key') or request.headers.get('Idempotency-Key'),
            ip_address=_client_ip(request),
        )
        return standard_response(data=data, message="Bet placed and funds locked.", status_code=status.HTTP_201_CREATED)


class DealView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = DealSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = TeenPattiGameService.deal_cards(
            user=request.user,
            room_id=ser.validated_data['room_id'],
            allow_bots=ser.validated_data.get('allow_bots', False),
            ip_address=_client_ip(request),
        )
        return standard_response(data=data, message="Cards dealt successfully.", status_code=status.HTTP_200_OK)


class CallView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = RoundActionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = TeenPattiGameService.call_chaal(
            user=request.user,
            round_id=ser.validated_data['round_id'],
            idempotency_key=ser.validated_data.get('idempotency_key') or request.headers.get('Idempotency-Key'),
            ip_address=_client_ip(request),
        )
        return standard_response(data=data, message="Call (Chaal) executed successfully.")


class RaiseView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = RaiseSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = TeenPattiGameService.raise_bet(
            user=request.user,
            round_id=ser.validated_data['round_id'],
            raise_amount=ser.validated_data['amount'],
            idempotency_key=ser.validated_data.get('idempotency_key') or request.headers.get('Idempotency-Key'),
            ip_address=_client_ip(request),
        )
        return standard_response(data=data, message="Raise executed successfully.")


class SeeCardsView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = RoundActionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = TeenPattiGameService.see_cards(
            user=request.user,
            round_id=ser.validated_data['round_id'],
            ip_address=_client_ip(request),
        )
        return standard_response(data=data, message="Cards revealed. Player is now Seen.")


class PackView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = RoundActionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = TeenPattiGameService.pack_fold(
            user=request.user,
            round_id=ser.validated_data['round_id'],
            ip_address=_client_ip(request),
        )
        return standard_response(data=data, message="Player packed.")


class ShowView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = RoundActionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = TeenPattiGameService.show_cards(
            user=request.user,
            round_id=ser.validated_data['round_id'],
            idempotency_key=ser.validated_data.get('idempotency_key') or request.headers.get('Idempotency-Key'),
            ip_address=_client_ip(request),
        )
        return standard_response(data=data, message="Show completed and round settled.")


class SideShowView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = SideShowSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = TeenPattiGameService.side_show(
            user=request.user,
            round_id=ser.validated_data['round_id'],
            action=ser.validated_data['action'],
            target_user_id=ser.validated_data.get('target_user_id'),
            request_id=ser.validated_data.get('request_id'),
            ip_address=_client_ip(request),
        )
        return standard_response(data=data, message="Side Show processed.")


class GameStateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        round_id = request.query_params.get('round_id')
        if not round_id:
            return standard_response(success=False, message="round_id query param is required.", status_code=status.HTTP_400_BAD_REQUEST)
        data = TeenPattiGameService.get_game_state(user=request.user, round_id=int(round_id))
        return standard_response(data=data, message="Game state retrieved.")


class GameResultView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        round_id = request.query_params.get('round_id')
        if not round_id:
            return standard_response(success=False, message="round_id query param is required.", status_code=status.HTTP_400_BAD_REQUEST)
        data = TeenPattiGameService.get_result(user=request.user, round_id=int(round_id))
        return standard_response(data=data, message="Game result retrieved.")


class SettleTableView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        round_id = request.data.get('round_id')
        if not round_id:
            return standard_response(success=False, message="round_id is required.", status_code=status.HTTP_400_BAD_REQUEST)
        is_win = bool(request.data.get('is_win', False))
        win_amount = request.data.get('win_amount', 0)
        winning_hand = str(request.data.get('winning_hand', 'Teen Patti Showdown'))
        data = TeenPattiGameService.settle_table_round(
            user=request.user,
            round_id=int(round_id),
            is_win=is_win,
            win_amount=win_amount,
            winning_hand=winning_hand,
            ip_address=_client_ip(request),
        )
        return standard_response(data=data, message="Table round settled.")

