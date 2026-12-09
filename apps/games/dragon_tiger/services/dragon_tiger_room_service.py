"""
Dragon Tiger Room Service.
Handles user entering room, active round lookup and room status synchronization.
"""
from typing import Optional, Dict, Any
from core.exceptions import EntityNotFoundException, ValidationException
from apps.games.dragon_tiger.repositories import DragonTigerRoomRepository, DragonTigerRoundRepository
from apps.games.dragon_tiger.constants import DragonTigerRoomStatus


class DragonTigerRoomService:
    """Business logic for room entrance and state inspection."""

    @classmethod
    def enter_room(cls, user, room_id: Optional[int] = None) -> Dict[str, Any]:
        """
        User enters a Dragon Tiger room.
        Fetches or creates default room, discovers/spawns active round,
        and returns room & round parameters.
        """
        from apps.games.services.game_config_guard import GameConfigGuard
        GameConfigGuard.validate_game_active('dragon-tiger')

        if room_id:
            room = DragonTigerRoomRepository.get_by_id(room_id)
            if not room:
                raise EntityNotFoundException(message=f"Dragon Tiger room with ID {room_id} not found.")
        else:
            room = DragonTigerRoomRepository.get_or_create_default_room()

        if room.status != DragonTigerRoomStatus.ACTIVE:
            raise ValidationException(message="This game room is currently closed or under maintenance.")

        from apps.games.services.live_round_service import LiveRoundService
        LiveRoundService.settle_if_due('DRAGON_TIGER')

        # Ensure active betting round exists (shared LiveGameRound if currently open)
        round_obj = DragonTigerRoundRepository.get_or_create_active_round(room)
        from apps.games.dragon_tiger.services.dragon_tiger_sync_service import DragonTigerSyncService
        snapshot = DragonTigerSyncService.build_round_snapshot(room, round_obj)

        return {
            **snapshot,
            "room_id": room.id,
            "room_name": room.room_name,
            "status": round_obj.status,
            "remaining_time": round_obj.remaining_time,
            "min_bet": float(room.min_bet),
            "max_bet": float(room.max_bet),
            "round_id": round_obj.id,
            "round_number": round_obj.round_number,
            "live_round_id": round_obj.live_round.round_id if round_obj.live_round_id else None,
        }

