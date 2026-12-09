"""
Dragon Tiger Round Repository.
"""
import uuid
from typing import Optional
from django.db import transaction
from django.utils import timezone
from apps.games.dragon_tiger.models import DragonTigerRoom, DragonTigerRound
from apps.games.dragon_tiger.constants import DragonTigerRoundStatus, DEFAULT_BETTING_SECONDS


class DragonTigerRoundRepository:
    """Handles database queries for Dragon Tiger Rounds."""

    @classmethod
    def get_active_round_for_room(cls, room: DragonTigerRoom, lock: bool = False) -> Optional[DragonTigerRound]:
        """Gets active round currently in betting_open status for room."""
        qs = DragonTigerRound.objects.filter(room=room, status=DragonTigerRoundStatus.BETTING_OPEN)
        if lock:
            qs = qs.select_for_update()
        return qs.order_by('-created_at').first()

    @classmethod
    def get_or_create_active_round(cls, room: DragonTigerRoom) -> DragonTigerRound:
        """Fetches active shared/open round or spawns a new betting_open round."""
        from apps.games.services.live_round_service import LiveRoundService

        lr = LiveRoundService.current_betting_round('DRAGON_TIGER')
        if lr:
            return cls.get_or_create_for_live_round(room, lr)

        active = cls.get_active_round_for_room(room)
        if active and active.live_round_id is None and active.remaining_time > 0:
            return active

        # If previous legacy round expired without deal, mark it dealing
        if active and active.live_round_id is None and active.remaining_time <= 0:
            active.status = DragonTigerRoundStatus.DEALING
            active.save(update_fields=['status', 'updated_at'])

        # Create placeholder room round (attached to LiveGameRound when bets arrive)
        round_number = f"DT-{timezone.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
        return DragonTigerRound.objects.create(
            room=room,
            round_number=round_number,
            status=DragonTigerRoundStatus.BETTING_OPEN,
            result='PENDING',
            betting_duration_seconds=DEFAULT_BETTING_SECONDS,
            started_at=timezone.now()
        )

    @classmethod
    def get_latest_round_for_room(cls, room: DragonTigerRoom, exclude_round_id: Optional[int] = None) -> Optional[DragonTigerRound]:
        """Fetches the most recent round of a room without ever creating one."""
        qs = DragonTigerRound.objects.filter(room=room)
        if exclude_round_id is not None:
            qs = qs.exclude(id=exclude_round_id)
        return qs.order_by('-created_at').first()

    @classmethod
    def get_by_id(cls, round_id: int, lock: bool = False) -> Optional[DragonTigerRound]:
        """Fetches round by ID, optionally under lock."""
        qs = DragonTigerRound.objects
        if lock:
            qs = qs.select_for_update()
        return qs.filter(id=round_id).first()

    @classmethod
    def get_for_live_round(
        cls,
        live_round,
        room: Optional[DragonTigerRoom] = None,
        lock: bool = False,
    ) -> Optional[DragonTigerRound]:
        """Fetches the Dragon Tiger round bound to a shared ``LiveGameRound``."""
        qs = DragonTigerRound.objects.filter(live_round=live_round)
        if room is not None:
            qs = qs.filter(room=room)
        if lock:
            qs = qs.select_for_update()
        return qs.order_by('-created_at', '-id').first()

    @classmethod
    @transaction.atomic
    def get_or_create_for_live_round(
        cls,
        room: DragonTigerRoom,
        live_round,
        candidate_round: Optional[DragonTigerRound] = None,
    ) -> DragonTigerRound:
        """Ensure a Dragon Tiger round row exists for a shared live round."""
        existing = cls.get_for_live_round(live_round, room=room, lock=True)
        if existing:
            return existing

        # Reuse the caller's empty unbound room round so its round_id remains stable.
        if (
            candidate_round is not None
            and candidate_round.room_id == room.id
            and candidate_round.live_round_id is None
            and candidate_round.status == DragonTigerRoundStatus.BETTING_OPEN
            and not candidate_round.bets.exists()
        ):
            candidate_round.live_round = live_round
            candidate_round.started_at = live_round.betting_started_at
            candidate_round.save(update_fields=['live_round', 'started_at', 'updated_at'])
            return candidate_round

        base_number = f"DT-{live_round.round_id}"
        round_number = (
            base_number
            if not DragonTigerRound.objects.filter(round_number=base_number).exists()
            else f"{base_number}-R{room.id}"
        )
        return DragonTigerRound.objects.create(
            room=room,
            round_number=round_number,
            status=DragonTigerRoundStatus.BETTING_OPEN,
            result='PENDING',
            betting_duration_seconds=DEFAULT_BETTING_SECONDS,
            started_at=live_round.betting_started_at,
            live_round=live_round,
        )

    @classmethod
    def complete_round(
        cls,
        round_obj: DragonTigerRound,
        result: str,
        dragon_card: dict,
        tiger_card: dict,
        sequence_outcome: str
    ) -> DragonTigerRound:
        """Updates round with final cards, winner result, and status."""
        round_obj.result = result
        round_obj.dragon_card = dragon_card
        round_obj.tiger_card = tiger_card
        round_obj.sequence_outcome = sequence_outcome
        round_obj.status = DragonTigerRoundStatus.COMPLETED
        round_obj.completed_at = timezone.now()
        round_obj.save(update_fields=[
            'result', 'dragon_card', 'tiger_card',
            'sequence_outcome', 'status', 'completed_at', 'updated_at'
        ])
        return round_obj

    @classmethod
    def get_recent_completed_rounds(cls, room: Optional[DragonTigerRoom] = None, limit: int = 15):
        """Fetches recent completed rounds for history and trend boards."""
        qs = DragonTigerRound.objects.filter(status=DragonTigerRoundStatus.COMPLETED)
        if room:
            qs = qs.filter(room=room)
        return qs.order_by('-completed_at')[:limit]

