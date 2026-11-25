"""
Match & Room Business Logic Service.
Handles room join, leave, simulation, and bot management.
"""
from apps.rooms.services import AdminMatchRoomService, RoomService
from apps.matches.repositories import RoomRepository


class MatchService:
    """Service handling match room lifecycles."""

    @classmethod
    def list_rooms(cls, game_id=None):
        return RoomRepository.get_active_rooms(game_id=game_id)

    @classmethod
    def get_room(cls, identifier):
        return RoomRepository.get_by_id_or_code(identifier)

    @classmethod
    def simulate_player_join(cls, room_id_or_code, user):
        room = RoomRepository.get_by_id_or_code(room_id_or_code)
        return AdminMatchRoomService.simulate_player_join(room=room, user=user)

    @classmethod
    def reset_joined_players(cls, room_id_or_code):
        room = RoomRepository.get_by_id_or_code(room_id_or_code)
        return AdminMatchRoomService.reset_joined_players(room=room)
