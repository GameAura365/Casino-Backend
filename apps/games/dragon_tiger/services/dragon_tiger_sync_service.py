"""
Authoritative Server-Side Synchronization Service for Dragon Tiger & Casino Manager.
Handles:
- Single source of truth for 2s Deal Now countdown + 18s Game Timer
- Real-time side-wise bet coin aggregation from confirmed DB bets
- Result declaration window enforcement (locked when <= 2s remaining)
- WebSocket broadcasting to User Portal and Casino Manager Portal
"""
import logging
import threading
import time
from datetime import timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import close_old_connections, transaction
from django.db.models import Count, Sum
from django.utils import timezone

from core.exceptions import (
    EntityNotFoundException,
    PermissionDeniedException,
    ValidationException,
)
from apps.games.dragon_tiger.constants import (
    DEAL_NOW_COUNTDOWN_SECONDS,
    DECLARATION_LOCKOUT_SECONDS,
    GAME_TIMER_SECONDS,
    MANAGER_DECLARE_WINDOW_SECONDS,
    DragonTigerRoundStatus,
    DragonTigerSelection,
)
from apps.games.dragon_tiger.models import DragonTigerBet, DragonTigerRoom, DragonTigerRound
from apps.games.dragon_tiger.repositories import (
    DragonTigerBetRepository,
    DragonTigerRoomRepository,
    DragonTigerRoundRepository,
)

logger = logging.getLogger('apps.games')

_ACTIVE_TIMER_THREADS: Dict[int, threading.Thread] = {}
_TIMER_LOCK = threading.Lock()


class DragonTigerSyncService:
    """Authoritative synchronization engine for Dragon Tiger rounds."""

    @staticmethod
    def get_bet_totals(round_obj: DragonTigerRound) -> Dict[str, Any]:
        """Aggregate confirmed bets side-wise from DB for the given round."""
        agg_rows = (
            DragonTigerBet.objects
            .filter(round=round_obj)
            .values('selection')
            .annotate(total_coins=Sum('amount'), bets_count=Count('id'))
        )
        by_side = {
            DragonTigerSelection.DRAGON: {'coins': Decimal('0.00'), 'count': 0},
            DragonTigerSelection.TIGER: {'coins': Decimal('0.00'), 'count': 0},
            DragonTigerSelection.TIE: {'coins': Decimal('0.00'), 'count': 0},
        }
        for row in agg_rows:
            sel = (row.get('selection') or '').upper()
            if sel in by_side:
                by_side[sel]['coins'] = row.get('total_coins') or Decimal('0.00')
                by_side[sel]['count'] = int(row.get('bets_count') or 0)

        dragon_coins = float(by_side[DragonTigerSelection.DRAGON]['coins'])
        tiger_coins = float(by_side[DragonTigerSelection.TIGER]['coins'])
        tie_coins = float(by_side[DragonTigerSelection.TIE]['coins'])
        dragon_bets = by_side[DragonTigerSelection.DRAGON]['count']
        tiger_bets = by_side[DragonTigerSelection.TIGER]['count']
        tie_bets = by_side[DragonTigerSelection.TIE]['count']

        total_coins = dragon_coins + tiger_coins + tie_coins
        total_bets = dragon_bets + tiger_bets + tie_bets

        individual_bets: List[Dict[str, Any]] = [
            {
                'bet_id': b.id,
                'user_id': b.user_id,
                'username': b.user.username,
                'selection': b.selection,
                'amount': float(b.amount),
                'win_status': b.win_status,
                'created_at': b.created_at.isoformat() if b.created_at else None,
            }
            for b in DragonTigerBet.objects.filter(round=round_obj).select_related('user').order_by('-created_at')[:50]
        ]

        return {
            'dragon_coins': dragon_coins,
            'dragon_bets': dragon_bets,
            'tiger_coins': tiger_coins,
            'tiger_bets': tiger_bets,
            'tie_coins': tie_coins,
            'tie_bets': tie_bets,
            'total_coins': total_coins,
            'total_bets': total_bets,
            'spot_bets': [
                {'spot': 'Dragon', 'selection': 'DRAGON', 'betsCount': dragon_bets, 'totalCoins': dragon_coins},
                {'spot': 'Tiger', 'selection': 'TIGER', 'betsCount': tiger_bets, 'totalCoins': tiger_coins},
                {'spot': 'Tie', 'selection': 'TIE', 'betsCount': tie_bets, 'totalCoins': tie_coins},
            ],
            'individual_bets': individual_bets,
        }

    @classmethod
    def _sync_round_phase_transitions(cls, round_obj: DragonTigerRound, now=None) -> DragonTigerRound:
        """Persist automatic phase transitions for legacy rounds; shared rounds use LiveGameRound."""
        now = now or timezone.now()
        if round_obj.live_round_id:
            from apps.games.services.live_round_service import LiveRoundService
            LiveRoundService.settle_if_due('DRAGON_TIGER', now=now)
            round_obj.refresh_from_db()
            return round_obj
        if round_obj.status in (DragonTigerRoundStatus.COMPLETED, DragonTigerRoundStatus.CANCELLED):
            return round_obj

        updated_fields: List[str] = []
        if round_obj.deal_now_started_at is not None:
            deal_end = round_obj.deal_now_started_at + timedelta(seconds=round_obj.deal_now_duration_seconds)
            if now >= deal_end and round_obj.game_started_at is None:
                round_obj.game_started_at = deal_end
                if round_obj.declaration_deadline is None:
                    round_obj.declaration_deadline = deal_end + timedelta(seconds=MANAGER_DECLARE_WINDOW_SECONDS)
                updated_fields.extend(['game_started_at', 'declaration_deadline'])

            timer_state = round_obj.get_timer_state(now=now)
            if (
                timer_state['phase'] == 'game_timer'
                and timer_state['manager_remaining_seconds'] <= 0
                and not round_obj.declaration_locked
            ):
                round_obj.declaration_locked = True
                updated_fields.append('declaration_locked')

        if updated_fields:
            updated_fields.append('updated_at')
            round_obj.save(update_fields=updated_fields)

        return round_obj

    @classmethod
    def build_round_snapshot(
        cls,
        room: DragonTigerRoom,
        round_obj: DragonTigerRound,
        now=None,
    ) -> Dict[str, Any]:
        """Build authoritative state payload shared by User Portal and Casino Manager Portal."""
        now = now or timezone.now()
        round_obj = cls._sync_round_phase_transitions(round_obj, now=now)
        timer = round_obj.get_timer_state(now=now)
        totals = cls.get_bet_totals(round_obj)
        lr = round_obj.live_round if round_obj.live_round_id else None

        decl_deadline = (
            lr.declaration_deadline
            if lr is not None
            else round_obj.declaration_deadline
        )
        betting_open = bool(lr.get_timer_state(now=now).get('betting_open')) if lr else (round_obj.status == DragonTigerRoundStatus.BETTING_OPEN)

        return {
            'game_type': 'DRAGON_TIGER',
            'game_session_id': f"DT-ROOM-{room.id}",
            'room_id': room.id,
            'room_name': room.room_name,
            'round_id': round_obj.id,
            'round_number': round_obj.round_number,
            'live_round_id': lr.round_id if lr else None,
            'status': round_obj.status,
            'phase': timer['phase'],
            'visible_in_manager': timer['visible_in_manager'],
            'betting_open': betting_open,
            'server_timestamp': now.isoformat(),
            'deal_now_started_at': round_obj.deal_now_started_at.isoformat() if round_obj.deal_now_started_at else None,
            'deal_now_duration_seconds': round_obj.deal_now_duration_seconds,
            'deal_now_remaining_seconds': timer['deal_now_remaining_seconds'],
            'game_started_at': round_obj.game_started_at.isoformat() if round_obj.game_started_at else None,
            'game_duration_seconds': round_obj.game_duration_seconds,
            'user_remaining_seconds': timer['user_remaining_seconds'],
            'game_remaining_seconds': timer['game_remaining_seconds'],
            'manager_remaining_seconds': timer['manager_remaining_seconds'],
            'betting_remaining_seconds': timer.get('betting_remaining_seconds', round_obj.remaining_time),
            'remaining_seconds': (
                timer['deal_now_remaining_seconds']
                if timer['phase'] == 'deal_countdown'
                else timer['declaration_remaining_seconds'] if lr else timer['game_remaining_seconds']
            ),
            'declaration_deadline': decl_deadline.isoformat() if decl_deadline else None,
            'declaration_remaining_seconds': timer['declaration_remaining_seconds'],
            'declaration_status': timer['declaration_status'],
            'can_declare_result': timer['can_declare_result'],
            'declared_result': round_obj.declared_result or None,
            'declared_at': round_obj.declared_at.isoformat() if round_obj.declared_at else None,
            'result': round_obj.result,
            'dragon_card': round_obj.dragon_card,
            'tiger_card': round_obj.tiger_card,
            'completed_at': round_obj.completed_at.isoformat() if round_obj.completed_at else None,
            'min_bet': float(room.min_bet),
            'max_bet': float(room.max_bet),
            **totals,
        }

    @classmethod
    def get_live_state(
        cls,
        room_id: Optional[int] = None,
        round_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Fetch current authoritative snapshot for reconnection / initial load."""
        from apps.games.services.live_round_service import LiveRoundService
        LiveRoundService.settle_if_due('DRAGON_TIGER')

        if room_id:
            room = DragonTigerRoomRepository.get_by_id(room_id)
            if not room:
                raise EntityNotFoundException(message=f"Dragon Tiger room with ID {room_id} not found.")
        else:
            room = DragonTigerRoomRepository.get_or_create_default_room()

        if round_id:
            round_obj = DragonTigerRoundRepository.get_by_id(round_id)
            if not round_obj or round_obj.room_id != room.id:
                raise EntityNotFoundException(message=f"Round #{round_id} not found in room {room.id}.")
        else:
            lr = LiveRoundService.current_betting_round('DRAGON_TIGER') or LiveRoundService.current_round('DRAGON_TIGER')
            if lr:
                round_obj = DragonTigerRoundRepository.get_or_create_for_live_round(room, lr)
            else:
                round_obj = (
                    DragonTigerRound.objects
                    .filter(
                        room=room,
                        status__in=[DragonTigerRoundStatus.BETTING_OPEN, DragonTigerRoundStatus.DEALING],
                    )
                    .order_by('-created_at')
                    .first()
                )
                if not round_obj:
                    round_obj = DragonTigerRoundRepository.get_or_create_active_round(room)

        return cls.build_round_snapshot(room, round_obj)

    @classmethod
    def broadcast_event(cls, room_id: int, event_type: str, payload: Dict[str, Any]) -> None:
        """Broadcast a synchronized event to both User Portal room group and Casino Manager group."""
        try:
            channel_layer = get_channel_layer()
            if channel_layer is None:
                return
            message = {
                'type': 'dragon_tiger_broadcast',
                'payload': {
                    'type': event_type,
                    **payload,
                },
            }
            async_to_sync(channel_layer.group_send)(f"dragon_tiger_room_{room_id}", message)
            async_to_sync(channel_layer.group_send)("casino_manager_live", message)
        except Exception as exc:
            logger.debug("[DT WS] Broadcast skipped/failed (%s): %s", event_type, exc)

    @classmethod
    def broadcast_bet_update(cls, room: DragonTigerRoom, round_obj: DragonTigerRound, bet: DragonTigerBet) -> None:
        """Broadcast bet_placed and bet_totals_updated after a confirmed DB bet."""
        snapshot = cls.build_round_snapshot(room, round_obj)
        cls.broadcast_event(
            room.id,
            'bet_placed',
            {
                'bet_id': bet.id,
                'user_id': bet.user_id,
                'username': bet.user.username,
                'selection': bet.selection,
                'bet_amount': float(bet.amount),
                **snapshot,
            },
        )
        cls.broadcast_event(room.id, 'bet_totals_updated', snapshot)

    @classmethod
    @transaction.atomic
    def trigger_deal_now(
        cls,
        room_id: int,
        round_id: int,
        user=None,
        start_background_timer: bool = True,
    ) -> Dict[str, Any]:
        """
        Start the authoritative 2-second Deal Now countdown followed by the 18-second game timer.
        Idempotent: duplicate Deal Now requests return the existing timer state without restarting.
        """
        room = DragonTigerRoomRepository.get_by_id(room_id, lock=True)
        if not room:
            raise EntityNotFoundException(message=f"Room with ID {room_id} not found.")

        round_obj = DragonTigerRoundRepository.get_by_id(round_id, lock=True)
        if not round_obj or round_obj.room_id != room.id:
            raise EntityNotFoundException(message=f"Round #{round_id} does not belong to room {room_id}.")

        bets = list(DragonTigerBetRepository.get_bets_for_round(round_obj, lock=True))
        if user and not (getattr(user, 'is_staff', False) or getattr(user, 'is_superuser', False) or getattr(user, 'is_admin_role', False)):
            if bets and not any(b.user_id == user.id for b in bets):
                raise PermissionDeniedException(message="You do not have a bet on this round.")

        if round_obj.status in (DragonTigerRoundStatus.COMPLETED, DragonTigerRoundStatus.CANCELLED):
            snapshot = cls.build_round_snapshot(room, round_obj)
            snapshot['already_started'] = True
            return snapshot

        now = timezone.now()
        from apps.games.services.live_round_service import LiveRoundService

        # Bind to the shared LiveGameRound cycle (20s betting / 10s declaration / 30s total)
        if not round_obj.live_round_id:
            lr = LiveRoundService.open_or_join('DRAGON_TIGER', now=now)
            round_obj = DragonTigerRoundRepository.get_or_create_for_live_round(
                room=room, live_round=lr, candidate_round=round_obj
            )
        else:
            lr = round_obj.live_round

        already_started = round_obj.deal_now_started_at is not None
        if not already_started:
            round_obj.deal_now_started_at = lr.betting_started_at
            round_obj.declaration_deadline = lr.declaration_deadline
            round_obj.save(update_fields=['deal_now_started_at', 'declaration_deadline', 'updated_at'])

        snapshot = cls.build_round_snapshot(room, round_obj, now=now)
        snapshot['already_started'] = already_started

        logger.info(
            "[DT DEAL NOW] room=%s round=%s live_round=%s declaration_deadline=%s",
            room.id, round_obj.id, lr.round_id, lr.declaration_deadline.isoformat(),
        )

        if not already_started:
            cls.broadcast_event(room.id, 'deal_now_started', snapshot)

        return snapshot

    @classmethod
    def _ensure_timer_thread(cls, room_id: int, round_id: int) -> None:
        with _TIMER_LOCK:
            existing = _ACTIVE_TIMER_THREADS.get(round_id)
            if existing and existing.is_alive():
                return
            t = threading.Thread(
                target=cls._run_authoritative_timer,
                args=(room_id, round_id),
                daemon=True,
                name=f"dt-timer-{round_id}",
            )
            _ACTIVE_TIMER_THREADS[round_id] = t
            t.start()

    @classmethod
    def _run_authoritative_timer(cls, room_id: int, round_id: int) -> None:
        """Authoritative 1-second tick loop driven by server timestamps."""
        close_old_connections()
        announced_game_start = False
        announced_decl_closed = False
        try:
            while True:
                time.sleep(1.0)
                close_old_connections()
                room = DragonTigerRoomRepository.get_by_id(room_id)
                round_obj = DragonTigerRoundRepository.get_by_id(round_id)
                if not room or not round_obj:
                    break
                if round_obj.status in (DragonTigerRoundStatus.COMPLETED, DragonTigerRoundStatus.CANCELLED):
                    break

                snapshot = cls.build_round_snapshot(room, round_obj)
                phase = snapshot['phase']

                if phase == 'game_timer' and not announced_game_start:
                    announced_game_start = True
                    cls.broadcast_event(room_id, 'game_timer_started', snapshot)
                    if snapshot['can_declare_result']:
                        cls.broadcast_event(room_id, 'result_declaration_open', snapshot)

                cls.broadcast_event(room_id, 'game_timer_updated', snapshot)

                if phase == 'game_timer' and snapshot['manager_remaining_seconds'] <= 0 and not announced_decl_closed:
                    announced_decl_closed = True
                    cls.broadcast_event(room_id, 'result_declaration_closed', snapshot)

                if phase == 'game_timer' and snapshot['user_remaining_seconds'] <= 0:
                    time.sleep(0.5)
                    close_old_connections()
                    latest = DragonTigerRoundRepository.get_by_id(round_id)
                    if latest and latest.status != DragonTigerRoundStatus.COMPLETED:
                        from apps.games.dragon_tiger.services.dragon_tiger_settlement_service import (
                            DragonTigerSettlementService,
                        )
                        try:
                            DragonTigerSettlementService.settle_round(room_id=room_id, round_id=round_id, user=None)
                        except Exception as exc:
                            logger.warning("[DT TIMER] Auto-settlement failed for round %s: %s", round_id, exc)
                    break
        finally:
            close_old_connections()
            with _TIMER_LOCK:
                _ACTIVE_TIMER_THREADS.pop(round_id, None)

    @classmethod
    @transaction.atomic
    def declare_result(
        cls,
        admin_user,
        room_id: int,
        round_id: int,
        winning_side: str,
    ) -> Dict[str, Any]:
        """
        Manager/Admin declares winning side during the valid window (game_remaining_seconds > 2).
        Rejects late, duplicate, unauthorized, or invalid declarations.
        """
        side = (winning_side or '').strip().upper()
        valid_sides = (DragonTigerSelection.DRAGON, DragonTigerSelection.TIGER, DragonTigerSelection.TIE)
        if side not in valid_sides:
            raise ValidationException(
                message=f"Invalid winning side '{winning_side}'. Valid choices: DRAGON, TIGER, TIE."
            )

        room = DragonTigerRoomRepository.get_by_id(room_id, lock=True)
        if not room:
            raise EntityNotFoundException(message=f"Dragon Tiger room #{room_id} not found.")

        round_obj = DragonTigerRoundRepository.get_by_id(round_id, lock=True)
        if not round_obj or round_obj.room_id != room.id:
            raise EntityNotFoundException(message=f"Round #{round_id} not found in room #{room_id}.")

        if round_obj.status in (DragonTigerRoundStatus.COMPLETED, DragonTigerRoundStatus.CANCELLED):
            raise ValidationException(message=f"Round #{round_obj.id} is already {round_obj.status}.")

        if round_obj.declared_result:
            raise ValidationException(
                message=f"Result '{round_obj.declared_result}' has already been declared for round #{round_obj.id}."
            )

        now = timezone.now()
        round_obj = cls._sync_round_phase_transitions(round_obj, now=now)
        timer = round_obj.get_timer_state(now=now)

        if not timer['can_declare_result']:
            if timer['phase'] in ('betting', 'deal_countdown'):
                raise ValidationException(
                    message="Result declaration opens after the 2-second Deal Now countdown completes."
                )
            raise ValidationException(
                message="Result declaration window has closed (final 2 seconds lockout)."
            )

        round_obj.declared_result = side
        round_obj.declared_by = admin_user
        round_obj.declared_at = now
        round_obj.save(update_fields=['declared_result', 'declared_by', 'declared_at', 'updated_at'])

        from apps.games.services.result_control_service import GameResultControlService
        GameResultControlService.admin_declare_result(
            admin_user=admin_user,
            game_type='DRAGON_TIGER',
            round_id=str(round_obj.id),
            winning_side=side,
        )

        snapshot = cls.build_round_snapshot(room, round_obj, now=now)
        cls.broadcast_event(room.id, 'game_result_declared', snapshot)
        return snapshot

