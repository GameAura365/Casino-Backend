"""
Public Match & Room Views.
Thin controller layer handling requests and responses for game lobbies.
"""
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from core.utils import standard_response
from apps.matches.serializers import GameRoomSerializer, RoomPlayerSerializer
from apps.matches.services import MatchService
from apps.matches.repositories import RoomRepository


class PublicRoomListView(APIView):
    """Lists playable rooms for a game."""
    permission_classes = [AllowAny]

    def get(self, request):
        game_id = request.query_params.get('game_id')
        rooms = MatchService.list_rooms(game_id=game_id)
        serializer = GameRoomSerializer(rooms, many=True)
        return standard_response(data=serializer.data, message="Rooms retrieved successfully")


class PublicRoomDetailView(APIView):
    """Retrieves specific room details and seated players."""
    permission_classes = [AllowAny]

    def get(self, request, room_id_or_code):
        room = MatchService.get_room(room_id_or_code)
        players = RoomRepository.get_players_in_room(room)
        return standard_response(
            data={
                "room": GameRoomSerializer(room).data,
                "players": RoomPlayerSerializer(players, many=True).data,
            },
            message="Room details retrieved",
        )

