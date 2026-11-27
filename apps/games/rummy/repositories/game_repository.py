"""
Repository for RummyGameSession and RummyPlayerGame data access.
"""
from typing import List, Optional
from apps.games.rummy.models import RummyGameSession, RummyPlayerGame, RummyRoom
from apps.games.rummy.exceptions import GameNotFoundError


class RummyGameRepository:
    """Encapsulates ORM queries for Rummy sessions and player seats."""

    @staticmethod
    def get_session(game_id, lock: bool = False) -> RummyGameSession:
        qs = (
            RummyGameSession.objects.select_related('room', 'current_turn', 'winner')
            if not lock
            else RummyGameSession.objects.select_for_update().select_related('room', 'current_turn', 'winner')
        )
        try:
            return qs.get(id=game_id)
        except (RummyGameSession.DoesNotExist, ValueError):
            raise GameNotFoundError(f"Rummy game session '{game_id}' not found.")

    @staticmethod
    def get_or_create_waiting_session(room: RummyRoom) -> RummyGameSession:
        session = (
            RummyGameSession.objects
            .select_for_update()
            .filter(room=room, status=RummyGameSession.Status.WAITING)
            .order_by('-created_at')
            .first()
        )
        if session is None:
            session = RummyGameSession.objects.create(room=room, status=RummyGameSession.Status.WAITING)
        return session

    @staticmethod
    def get_latest_session_for_room(room_id) -> Optional[RummyGameSession]:
        return (
            RummyGameSession.objects
            .select_related('room', 'current_turn', 'winner')
            .filter(room_id=room_id)
            .order_by('-created_at')
            .first()
        )

    @staticmethod
    def get_latest_session_for_user(user) -> Optional[RummyGameSession]:
        pg = (
            RummyPlayerGame.objects
            .select_related('game', 'game__room', 'game__current_turn', 'game__winner')
            .filter(user=user)
            .order_by('-joined_at')
            .first()
        )
        return pg.game if pg else None

    @staticmethod
    def get_players(game: RummyGameSession, lock: bool = False) -> List[RummyPlayerGame]:
        qs = RummyPlayerGame.objects.select_related('user').filter(game=game).order_by('seat_index', 'joined_at')
        if lock:
            qs = qs.select_for_update()
        return list(qs)

    @staticmethod
    def get_player(game: RummyGameSession, user, lock: bool = False) -> Optional[RummyPlayerGame]:
        qs = RummyPlayerGame.objects.select_related('user').filter(game=game, user=user)
        if lock:
            qs = qs.select_for_update()
        return qs.first()

    @staticmethod
    def get_active_players(game: RummyGameSession) -> List[RummyPlayerGame]:
        return list(
            RummyPlayerGame.objects
            .select_related('user')
            .filter(game=game, status=RummyPlayerGame.Status.PLAYING)
            .order_by('seat_index', 'joined_at')
        )

