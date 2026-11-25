"""
Room & Match Repository.
Encapsulates database access for GameRoom and Room entities.
"""
from django.db.models import Q
from apps.matches.models import GameRoom, RoomPlayer, Room
from core.exceptions import EntityNotFoundException


class RoomRepository:
    """Repository handling GameRoom queries."""

    @classmethod
    def get_active_rooms(cls, game_id=None):
        qs = GameRoom.objects.filter(is_active=True, status=GameRoom.Status.ACTIVE).select_related('game')
        if game_id:
            qs = qs.filter(game_id=game_id)
        return qs.order_by('-created_at')

    @classmethod
    def get_by_id_or_code(cls, identifier) -> GameRoom:
        ident_str = str(identifier).strip()
        if ident_str.isdigit():
            room = GameRoom.objects.filter(id=int(ident_str)).select_related('game').first()
        else:
            room = GameRoom.objects.filter(room_code__iexact=ident_str).select_related('game').first()

        if not room:
            raise EntityNotFoundException(message=f"GameRoom '{identifier}' not found.")
        return room

    @classmethod
    def get_players_in_room(cls, room: GameRoom):
        return RoomPlayer.objects.filter(room=room).select_related('user').order_by('seat_number')

