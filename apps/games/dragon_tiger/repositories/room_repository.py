"""
Dragon Tiger Room Repository.
"""
from typing import Optional
from apps.games.dragon_tiger.models import DragonTigerRoom
from apps.games.dragon_tiger.constants import DragonTigerRoomStatus, DEFAULT_MIN_BET, DEFAULT_MAX_BET


class DragonTigerRoomRepository:
    """Handles database queries for Dragon Tiger Rooms."""

    @classmethod
    def get_or_create_default_room(cls) -> DragonTigerRoom:
        """Fetches the primary default room or creates one if none exists."""
        room = DragonTigerRoom.objects.filter(status=DragonTigerRoomStatus.ACTIVE).order_by('id').first()
        if not room:
            room = DragonTigerRoom.objects.create(
                room_name="Standard Dragon Tiger Table",
                min_bet=DEFAULT_MIN_BET,
                max_bet=DEFAULT_MAX_BET,
                status=DragonTigerRoomStatus.ACTIVE,
                sequence_index=0
            )
        return room

    @classmethod
    def get_by_id(cls, room_id: int, lock: bool = False) -> Optional[DragonTigerRoom]:
        """Fetches room by primary key, with optional select_for_update."""
        qs = DragonTigerRoom.objects
        if lock:
            qs = qs.select_for_update()
        return qs.filter(id=room_id).first()

    @classmethod
    def advance_sequence_index(cls, room: DragonTigerRoom, sequence_length: int) -> int:
        """Advances demo sequence cursor and saves."""
        current = room.sequence_index
        room.sequence_index = (current + 1) % max(1, sequence_length)
        room.save(update_fields=['sequence_index', 'updated_at'])
        return current

