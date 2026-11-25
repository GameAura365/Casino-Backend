"""
Matches Domain Models Package.
Re-exports room and session models to maintain 100% database schema compatibility.
"""
from apps.rooms.models import (
    Room,
    RoomParticipant,
    GameRoom,
    RoomBotConfiguration,
    RoomPlayer,
)
from apps.game_sessions.models import (
    GameSession,
    GameParticipant,
    GameResult,
)

__all__ = [
    'Room',
    'RoomParticipant',
    'GameRoom',
    'RoomBotConfiguration',
    'RoomPlayer',
    'GameSession',
    'GameParticipant',
    'GameResult',
]

