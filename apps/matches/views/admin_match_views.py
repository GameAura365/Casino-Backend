"""
Admin Match Room Views.
Thin controller layer for superadmin match room management.
"""
from rest_framework import status
from rest_framework.views import APIView
from core.permissions import IsAdminRole
from core.utils import standard_response
from apps.matches.serializers import GameRoomSerializer
from apps.matches.services import MatchService


class AdminMatchRoomListCreateView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        rooms = MatchService.list_rooms()
        serializer = GameRoomSerializer(rooms, many=True)
        return standard_response(data=serializer.data, message="Admin rooms retrieved")


class AdminMatchRoomActionView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, room_id, action=None):
        target_action = action or request.data.get('action')

        if target_action == 'simulate-join':
            res = MatchService.simulate_player_join(room_id, request.user)
            return standard_response(data=res, message="Simulated player join successful")
        elif target_action == 'reset-joined':
            res = MatchService.reset_joined_players(room_id)
            return standard_response(data=res, message="Room players reset successfully")

        return standard_response(data=None, message="Unknown action", status_code=status.HTTP_400_BAD_REQUEST)

