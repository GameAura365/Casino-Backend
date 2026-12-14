"""
Rummy Room Views: List rooms & POST /api/rooms/join.
"""
from rest_framework import status
from rest_framework.response import Response
from apps.games.rummy.repositories import RummyRoomRepository
from apps.games.rummy.serializers import JoinRoomSerializer, RummyRoomSerializer
from apps.games.rummy.services import RummyRoomService
from .base import RummyBaseAPIView


class RummyRoomListView(RummyBaseAPIView):
    """GET: List available Rummy rooms."""

    def get(self, request):
        RummyRoomRepository.ensure_default_rooms()
        rooms = RummyRoomRepository.list_open_rooms()
        return Response({
            'success': True,
            'rooms': RummyRoomSerializer(rooms, many=True).data,
        })


class RummyJoinRoomView(RummyBaseAPIView):
    """POST /api/rooms/join: Validate balance, deduct bet, and join Rummy session."""

    def post(self, request):
        serializer = JoinRoomSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = RummyRoomService.join_room(
            user=request.user,
            room_id=serializer.validated_data['room_id'],
            bet_amount=serializer.validated_data['bet_amount'],
        )
        return Response({'success': True, 'data': result}, status=status.HTTP_200_OK)


class RummyLeaveRoomView(RummyBaseAPIView):
    """POST /api/rummy/rooms/leave/ - Leave a WAITING Rummy session and refund entry bet."""

    def post(self, request):
        from decimal import Decimal
        from django.db import transaction
        from apps.games.rummy.models import RummyGameSession, RummyPlayerGame
        from apps.wallets.services import WalletService
        from apps.wallets.models import WalletTransaction

        game_id = request.data.get('game_id')
        room_id = request.data.get('room_id')

        with transaction.atomic():
            qs = RummyPlayerGame.objects.select_for_update().select_related('game').filter(
                user=request.user,
                game__status=RummyGameSession.Status.WAITING,
            )
            if game_id:
                qs = qs.filter(game_id=game_id)
            elif room_id:
                qs = qs.filter(game__room_id=room_id)
            player_row = qs.first()
            if not player_row:
                return Response(
                    {'success': False, 'message': 'No waiting Rummy session found to leave.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            game = RummyGameSession.objects.select_for_update().get(id=player_row.game_id)
            refund_amount = player_row.bet_amount or Decimal('0.00')
            game.pot_amount = max(Decimal('0.00'), game.pot_amount - refund_amount)
            game.save(update_fields=['pot_amount', 'updated_at'])
            player_row.delete()

            wallet = WalletService.get_or_create_wallet(request.user)
            if refund_amount > Decimal('0.00'):
                wallet, _ = WalletService.credit_coins(
                    user=request.user,
                    amount=refund_amount,
                    category=WalletTransaction.Category.REFUND,
                    reference_id=f"RUMMY-LEAVE-{game.id}-{request.user.id}",
                    description=f"Rummy Room Leave Refund ({game.id})",
                )

        return Response({
            'success': True,
            'message': 'Left Rummy room and refunded buy-in.',
            'data': {
                'game_id': str(game.id),
                'refunded_amount': float(refund_amount),
                'wallet_balance': float(wallet.available_coins),
            },
        }, status=status.HTTP_200_OK)

