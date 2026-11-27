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

