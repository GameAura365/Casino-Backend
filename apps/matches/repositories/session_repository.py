"""
Game Session Repository.
Encapsulates database queries for GameSession and GameResult.
"""
from apps.matches.models import GameSession, GameResult, GameParticipant
from core.exceptions import EntityNotFoundException


class SessionRepository:
    """Repository handling GameSession queries."""

    @classmethod
    def get_by_code(cls, session_code: str) -> GameSession:
        session = GameSession.objects.filter(session_code__iexact=str(session_code).strip()).select_related('game_room', 'room').first()
        if not session:
            raise EntityNotFoundException(message=f"Game session '{session_code}' not found.")
        return session

    @classmethod
    def get_session_participants(cls, session: GameSession):
        return GameParticipant.objects.filter(session=session).select_related('user').order_by('seat_number')

    @classmethod
    def get_result(cls, session: GameSession) -> GameResult:
        return GameResult.objects.filter(session=session).first()

