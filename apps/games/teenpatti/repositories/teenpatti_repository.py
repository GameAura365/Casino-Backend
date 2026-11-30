"""
Repository Layer for Enterprise Teen Patti.
"""
import hashlib
from typing import Optional, List
from ..models import (
    TeenPattiRoom,
    TeenPattiRound,
    TeenPattiPlayer,
    TeenPattiBet,
    TeenPattiAuditLog,
)
from ..constants import TeenPattiRoundStatus, TeenPattiPlayerStatus


class TeenPattiRepository:
    """Encapsulates database queries with row-level locking where needed."""

    @staticmethod
    def get_room(room_id: Optional[int] = None, room_code: Optional[str] = None, lock: bool = False) -> Optional[TeenPattiRoom]:
        qs = TeenPattiRoom.objects.select_for_update() if lock else TeenPattiRoom.objects
        if room_id is not None:
            return qs.filter(id=room_id).first()
        if room_code:
            return qs.filter(room_code=room_code).first()
        return None

    @staticmethod
    def get_round(round_id: Optional[int] = None, round_code: Optional[str] = None, lock: bool = False) -> Optional[TeenPattiRound]:
        qs = TeenPattiRound.objects.select_for_update() if lock else TeenPattiRound.objects
        if round_id is not None:
            return qs.filter(id=round_id).first()
        if round_code:
            return qs.filter(round_code=round_code).first()
        return None

    @staticmethod
    def get_active_round_for_room(room: TeenPattiRoom, lock: bool = False) -> Optional[TeenPattiRound]:
        qs = TeenPattiRound.objects.select_for_update() if lock else TeenPattiRound.objects
        return qs.filter(
            room=room,
            status__in=[TeenPattiRoundStatus.WAITING, TeenPattiRoundStatus.BETTING]
        ).order_by('-created_at').first()

    @staticmethod
    def get_active_players(round_obj: TeenPattiRound, lock: bool = False) -> List[TeenPattiPlayer]:
        qs = TeenPattiPlayer.objects.select_for_update() if lock else TeenPattiPlayer.objects
        return list(
            qs.filter(round=round_obj, status=TeenPattiPlayerStatus.ACTIVE)
            .select_related('user')
            .order_by('seat_number')
        )

    @staticmethod
    def get_room_players(room: TeenPattiRoom, round_obj: Optional[TeenPattiRound] = None) -> List[TeenPattiPlayer]:
        qs = TeenPattiPlayer.objects.filter(room=room)
        if round_obj is not None:
            qs = qs.filter(round=round_obj)
        else:
            qs = qs.filter(round__isnull=True)
        return list(qs.select_related('user').order_by('seat_number'))

    @staticmethod
    def scope_idempotency_key(
        idempotency_key: Optional[str],
        user=None,
        round_id: Optional[int] = None,
    ) -> Optional[str]:
        """
        Idempotency keys are private to a player (and round), never global.
        A second player reusing the same key must not receive the first player's
        bet response. Keys are kept short enough for the model's 100-char column.
        """
        if not idempotency_key:
            return None
        user_id = getattr(user, 'id', None) or 0
        prefix = f"u{user_id}|r{round_id if round_id is not None else '*'}|"
        raw = f"{prefix}{idempotency_key}"
        if len(raw) <= 100:
            return raw
        digest = hashlib.sha1(f"{user_id}|{round_id}|{idempotency_key}".encode()).hexdigest()
        return f"{prefix}{digest}"[:100]

    @classmethod
    def check_idempotency(
        cls,
        idempotency_key: Optional[str],
        user=None,
        round_id: Optional[int] = None,
    ) -> Optional[TeenPattiBet]:
        if not idempotency_key:
            return None
        scoped_key = cls.scope_idempotency_key(idempotency_key, user=user, round_id=round_id)
        qs = TeenPattiBet.objects.filter(idempotency_key=scoped_key)
        if round_id is None and getattr(user, 'id', None):
            # place_bet may create the round after the key is supplied, so also
            # match an earlier key from this same player on any of their rounds.
            qs = TeenPattiBet.objects.filter(
                idempotency_key__startswith=f"u{user.id}|",
                idempotency_key__endswith=f"|{idempotency_key}",
            )
        return qs.first()

    @staticmethod
    def log_audit(action: str, user=None, round_obj=None, details: dict = None, ip_address: str = None) -> TeenPattiAuditLog:
        return TeenPattiAuditLog.objects.create(
            round=round_obj,
            user=user,
            action=action,
            details=details or {},
            ip_address=ip_address,
        )

