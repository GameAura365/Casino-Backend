"""
Repository for RummyRoom data access.
"""
from typing import Optional
from apps.games.rummy.models import RummyRoom
from apps.games.rummy.exceptions import RoomNotFoundError


class RummyRoomRepository:
    """Encapsulates all ORM queries for RummyRoom."""

    @staticmethod
    def get_by_id(room_id, lock: bool = False) -> RummyRoom:
        qs = RummyRoom.objects.select_for_update() if lock else RummyRoom.objects
        try:
            return qs.get(id=room_id)
        except (RummyRoom.DoesNotExist, ValueError):
            raise RoomNotFoundError(f"Rummy room '{room_id}' not found.")

    @staticmethod
    def ensure_default_rooms():
        """Create default multiplayer Rummy tables (min 2 players) if none exist."""
        if RummyRoom.objects.exists():
            return
        from decimal import Decimal
        defaults = [
            ('Classic Rummy Table', Decimal('50.00'), Decimal('5000.00')),
            ('Silver Rummy Table', Decimal('100.00'), Decimal('10000.00')),
            ('VIP Rummy Table', Decimal('500.00'), Decimal('25000.00')),
        ]
        for name, min_b, max_b in defaults:
            RummyRoom.objects.get_or_create(
                room_name=name,
                defaults={
                    'min_bet': min_b,
                    'max_bet': max_b,
                    'min_players': 2,
                    'max_players': 6,
                },
            )

    @staticmethod
    def list_open_rooms():
        return RummyRoom.objects.filter(status__in=[RummyRoom.Status.OPEN, RummyRoom.Status.IN_GAME])

    @staticmethod
    def save(room: RummyRoom, update_fields: Optional[list] = None) -> RummyRoom:
        if update_fields:
            room.save(update_fields=update_fields)
        else:
            room.save()
        return room

