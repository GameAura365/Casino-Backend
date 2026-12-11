"""
Shared casino round orchestration for Dragon Tiger, Andhra Bhar and Lucky 7.

Teen Patti is intentionally **not** part of this cycle anymore: it keeps its
legacy poker table flow.  The ``TEENPATTI`` enum value remains for backwards
compatibility, and any leftover shared Teen Patti round is simply cancelled.

Cycle (per ``LiveGameRound``):

* ``t = 0``   Deal Now opens a shared round.
* ``t = 20``  Betting closes; no new joins/bets are accepted.
* ``t = 35``  Manager declaration deadline (the 15 second window is
              t = 20s .. t = 35s). If no manager/administrator has declared a
              winner, the round auto-settles to the side with the **least
              total stake**.
* ``t = 35``  Round ends / result display finishes.

Settlement is lazy: whenever a relevant endpoint (live engines, status,
result, place bet, deal, declare) is polled we settle any round whose
declaration deadline has passed.  This keeps the system worker-free while the
countdowns remain authoritative.
"""
import logging
from decimal import Decimal
from typing import Dict, Any, Optional

from django.db import transaction
from django.utils import timezone

from apps.games.models import LiveGameRound

logger = logging.getLogger(__name__)

AB = LiveGameRound.GameType.ANDHRA_BHAR
L7 = LiveGameRound.GameType.LUCKY_7
DT = LiveGameRound.GameType.DRAGON_TIGER
TP = LiveGameRound.GameType.TEENPATTI

GAME_SLUG_MAP = {
    'andhra_bhar': AB,
    'andhra-bhar': AB,
    'andar-bahar': AB,
    'andhar-bahar': AB,
    'lucky_7': L7,
    'lucky-7': L7,
    'lucky7': L7,
    'dragon_tiger': DT,
    'dragon-tiger': DT,
    'dragontiger': DT,
    'dt': DT,
    'teenpatti': TP,
    'teen_patti': TP,
    'teen-patti': TP,
    'teen-patti-master': TP,
}

# Slugs used to lock the stable ``Game`` row so concurrent first Deal Now clicks
# cannot create two overlapping live rounds for the same game.
GAME_SLUGS_BY_TYPE = {
    AB: ['andar-bahar', 'andhar-bahar', 'andhra-bhar', 'andhra_bhar'],
    L7: ['lucky-7', 'lucky_7', 'lucky7'],
    DT: ['dragon-tiger', 'dragontiger', 'dragon_tiger'],
    TP: ['teen-patti', 'teen-patti-master', 'teenpatti', 'teen_patti'],
}


def normalize_game_type(raw: str) -> str:
    key = (raw or '').strip().lower().replace(' ', '-')
    return GAME_SLUG_MAP.get(key, (raw or '').strip().upper().replace('-', '_'))


class LiveRoundService:
    """Owns the shared round lifecycle for the three migrated games."""

    # ------------------------------------------------------------------
    # Round discovery / creation
    # ------------------------------------------------------------------
    @classmethod
    def open_or_join(cls, game_type: str, now=None) -> LiveGameRound:
        """Return the currently open 20s betting round, or open a new one.

        Every player pressing Deal Now within the 20s betting window joins the
        same ``LiveGameRound``. Once 20 seconds have elapsed for that round,
        it transitions to ``DECLARATION`` (for the manager's 15s declaration
        window) and the next Deal Now immediately opens a fresh shared round.
        """
        gt = normalize_game_type(game_type)
        now = now or timezone.now()

        # Housekeeping: settle any expired round up-front.
        cls.settle_if_due(gt, now=now)

        with transaction.atomic():
            # Serialize concurrent Deal Now clicks per game by locking the stable
            # Game configuration row (the LiveGameRound row may not exist yet).
            from apps.games.models import Game
            Game.objects.select_for_update().filter(
                slug__in=GAME_SLUGS_BY_TYPE.get(gt, [])
            ).first()

            current = (
                LiveGameRound.objects.select_for_update()
                .filter(
                    game_type=gt,
                    status=LiveGameRound.Status.BETTING_OPEN,
                )
                .order_by('-betting_started_at', '-id')
                .first()
            )
            if current:
                if now < current.betting_closes_at:
                    return current
                if now >= current.declaration_deadline:
                    cls._auto_settle(current, now=now)
                else:
                    # Hand this round off to the 15s Manager declaration window
                    # so a fresh 20s betting round can start immediately.
                    current.status = LiveGameRound.Status.DECLARATION
                    current.save(update_fields=['status'])

            created = LiveGameRound.create_for_game(gt, now=now)
            transaction.on_commit(lambda g=gt: cls._notify_manager_live(g))
            return created

    @staticmethod
    def _notify_manager_live(game_type: str, event_type: str = 'live_round_started') -> None:
        try:
            from asgiref.sync import async_to_sync
            from channels.layers import get_channel_layer

            layer = get_channel_layer()
            if layer is not None:
                async_to_sync(layer.group_send)(
                    'casino_manager_live',
                    {
                        'type': 'dragon_tiger_broadcast',
                        'payload': {'type': event_type, 'game_type': game_type},
                    },
                )
        except Exception:
            pass

    @classmethod
    def current_betting_round(cls, game_type: str, now=None) -> Optional[LiveGameRound]:
        """Return the currently open 20s betting round, if any."""
        gt = normalize_game_type(game_type)
        now = now or timezone.now()
        cls.settle_if_due(gt, now=now)
        return (
            LiveGameRound.objects
            .filter(
                game_type=gt,
                status=LiveGameRound.Status.BETTING_OPEN,
                betting_closes_at__gt=now,
            )
            .order_by('-betting_started_at', '-id')
            .first()
        )

    @classmethod
    def current_round(cls, game_type: str, now=None) -> Optional[LiveGameRound]:
        """Priority: undeclared round in its 15s declaration window -> open betting round -> recent result."""
        gt = normalize_game_type(game_type)
        now = now or timezone.now()
        cls.settle_if_due(gt, now=now)

        declaring = (
            LiveGameRound.objects
            .filter(
                game_type=gt,
                status__in=[LiveGameRound.Status.BETTING_OPEN, LiveGameRound.Status.DECLARATION],
                betting_closes_at__lte=now,
                declaration_deadline__gt=now,
                winning_side='',
            )
            .order_by('declaration_deadline', 'id')
            .first()
        )
        if declaring:
            return declaring

        betting = (
            LiveGameRound.objects
            .filter(
                game_type=gt,
                status=LiveGameRound.Status.BETTING_OPEN,
                betting_closes_at__gt=now,
            )
            .order_by('-betting_started_at', '-id')
            .first()
        )
        if betting:
            return betting

        return (
            LiveGameRound.objects
            .filter(
                game_type=gt,
                status=LiveGameRound.Status.COMPLETED,
                settled_at__gte=now - timezone.timedelta(minutes=5),
            )
            .order_by('-settled_at', '-id')
            .first()
        )

    # ------------------------------------------------------------------
    # Lazy settlement
    # ------------------------------------------------------------------
    @classmethod
    def settle_if_due(cls, game_type: str = None, now=None) -> int:
        """Settle every round whose manager declaration window has elapsed."""
        now = now or timezone.now()
        qs = LiveGameRound.objects.filter(
            status__in=[LiveGameRound.Status.BETTING_OPEN, LiveGameRound.Status.DECLARATION],
            declaration_deadline__lte=now,
        )
        if game_type:
            qs = qs.filter(game_type=normalize_game_type(game_type))
        settled = 0
        for lr in list(qs.order_by('declaration_deadline')[:100]):
            try:
                cls._auto_settle(lr, now=now)
                settled += 1
            except Exception:  # pragma: no cover - defensive
                logger.exception("[LIVE-ROUND] auto settlement failed for %s", lr.round_id)
        return settled

    @classmethod
    @transaction.atomic
    def _auto_settle(cls, live_round: LiveGameRound, now=None) -> None:
        now = now or timezone.now()
        lr = LiveGameRound.objects.select_for_update().filter(pk=live_round.pk).first()
        if not lr or lr.status in (LiveGameRound.Status.COMPLETED, LiveGameRound.Status.CANCELLED):
            return

        if lr.game_type == AB:
            from apps.games.andhra_bhar.models import AndhraBharGameRound
            from apps.games.andhra_bhar.services.andhra_bhar_service import AndhraBharService

            bets = list(AndhraBharGameRound.objects.filter(
                live_round=lr, game_status='STARTED'
            ))
            totals: Dict[str, Decimal] = {}
            counts: Dict[str, int] = {}
            for bet in bets:
                side = (bet.selected_side or '').upper()
                totals[side] = totals.get(side, Decimal('0.00')) + Decimal(str(bet.bet_amount or 0))
                counts[side] = counts.get(side, 0) + 1
            if not bets:
                cls._cancel(lr, 'No bets placed during the betting window.')
                return
            side = LiveGameRound.pick_least_total_side(totals, counts, game_type=AB)
            AndhraBharService.settle_live_round(lr, side, outcome_source='AUTO')

        elif lr.game_type == L7:
            from apps.games.lucky_7.models import Lucky7Bet
            from apps.games.lucky_7.services.lucky_7_service import Lucky7Service

            bets = list(Lucky7Bet.objects.filter(live_round=lr, win_status='PENDING'))
            totals = {}
            counts = {}
            for bet in bets:
                side = (bet.bet_type or '').upper()
                totals[side] = totals.get(side, Decimal('0.00')) + Decimal(str(bet.bet_amount or 0))
                counts[side] = counts.get(side, 0) + 1
            if not bets:
                cls._cancel(lr, 'No bets placed during the betting window.')
                return
            side = LiveGameRound.pick_least_total_side(totals, counts, game_type=L7)
            Lucky7Service.settle_live_round(lr, side, outcome_source='AUTO')

        elif lr.game_type == DT:
            from apps.games.dragon_tiger.models import DragonTigerBet
            from apps.games.dragon_tiger.constants import DragonTigerWinStatus
            from apps.games.dragon_tiger.services.dragon_tiger_settlement_service import (
                DragonTigerSettlementService,
            )

            bets = list(DragonTigerBet.objects.filter(
                round__live_round=lr,
                win_status=DragonTigerWinStatus.PENDING,
            ))
            totals = {}
            counts = {}
            for bet in bets:
                side = (bet.selection or '').upper()
                totals[side] = totals.get(side, Decimal('0.00')) + Decimal(str(bet.amount or 0))
                counts[side] = counts.get(side, 0) + 1
            if not bets:
                cls._cancel(lr, 'No bets placed during the betting window.')
                return
            side = LiveGameRound.pick_least_total_side(totals, counts, game_type=DT)
            DragonTigerSettlementService.settle_live_round(lr, side, outcome_source='AUTO')

        elif lr.game_type == TP:
            # Teen Patti was reverted to its legacy table flow; cancel any
            # leftover shared TP round so it cannot block the next deal.
            cls._cancel(lr, 'Teen Patti uses the legacy table flow.')

    @classmethod
    def _cancel(cls, live_round: LiveGameRound, reason: str) -> None:
        live_round.status = LiveGameRound.Status.CANCELLED
        live_round.settled_at = timezone.now()
        live_round.metadata = {**(live_round.metadata or {}), 'cancel_reason': reason}
        live_round.save(update_fields=['status', 'settled_at', 'metadata'])

    # ------------------------------------------------------------------
    # Manager / administrator declaration
    # ------------------------------------------------------------------
    @classmethod
    @transaction.atomic
    def declare(cls, game_type: str, round_id, winning_side: str, manager_user=None) -> LiveGameRound:
        gt = normalize_game_type(game_type)
        now = timezone.now()
        lr = None
        if round_id:
            lr = LiveGameRound.objects.select_for_update().filter(
                game_type=gt, round_id=str(round_id)
            ).first()
            if not lr and str(round_id).isdigit():
                lr = LiveGameRound.objects.select_for_update().filter(
                    game_type=gt, id=int(round_id)
                ).first()
            if not lr and gt == DT and str(round_id).isdigit():
                lr = LiveGameRound.objects.select_for_update().filter(
                    game_type=gt, dragon_tiger_rounds__id=int(round_id)
                ).first()
        if not lr:
            lr = cls.current_round(gt, now=now)
        if not lr:
            from core.exceptions import EntityNotFoundException
            raise EntityNotFoundException(message="No live round found to declare.")
        if lr.status == LiveGameRound.Status.COMPLETED:
            from core.exceptions import ValidationException
            if lr.winning_side and str(lr.winning_side) == str(winning_side).upper():
                return lr
            raise ValidationException(message="This round has already been settled.")
        if now > lr.declaration_deadline:
            from core.exceptions import ValidationException
            raise ValidationException(message="The 15-second manager declaration window has closed.")

        canonical = (winning_side or '').strip()

        if gt == AB:
            side = canonical.upper()
            if side not in ('ANDHRA', 'BHAR'):
                from core.exceptions import ValidationException
                raise ValidationException(message=f"Invalid winning side '{winning_side}' for Andar Bahar.")
            from apps.games.andhra_bhar.services.andhra_bhar_service import AndhraBharService
            AndhraBharService.settle_live_round(lr, side, outcome_source='MANAGER', declared_by=manager_user)

        elif gt == L7:
            side = canonical.upper()
            if side not in ('BELOW_7', 'EXACT_7', 'ABOVE_7'):
                from core.exceptions import ValidationException
                raise ValidationException(message=f"Invalid winning side '{winning_side}' for Lucky 7.")
            from apps.games.lucky_7.services.lucky_7_service import Lucky7Service
            Lucky7Service.settle_live_round(lr, side, outcome_source='MANAGER', declared_by=manager_user)

        elif gt == DT:
            side = canonical.upper()
            if side not in ('DRAGON', 'TIGER', 'TIE'):
                from core.exceptions import ValidationException
                raise ValidationException(message=f"Invalid winning side '{winning_side}' for Dragon Tiger.")
            from apps.games.dragon_tiger.services.dragon_tiger_settlement_service import (
                DragonTigerSettlementService,
            )
            DragonTigerSettlementService.settle_live_round(
                lr, side, outcome_source='MANAGER', declared_by=manager_user
            )

        elif gt == TP:
            from core.exceptions import ValidationException
            raise ValidationException(
                message="Live declaration is not supported for Teen Patti."
            )
        else:
            from core.exceptions import ValidationException
            raise ValidationException(message=f"Live declaration not supported for '{game_type}'.")

        lr.refresh_from_db()
        transaction.on_commit(lambda g=gt: cls._notify_manager_live(g, event_type='round_declared'))
        return lr

    # ------------------------------------------------------------------
    # Snapshots for the player UI
    # ------------------------------------------------------------------
    @classmethod
    def snapshot(cls, game_type: str, user=None, now=None) -> Dict[str, Any]:
        gt = normalize_game_type(game_type)
        now = now or timezone.now()
        lr = cls.current_round(gt, now=now)
        if not lr:
            return {
                'round_id': None,
                'game_type': gt,
                'phase': 'IDLE',
                'status': 'IDLE',
                'betting_open': False,
                'betting_closed': False,
                'betting_remaining_seconds': 0,
                'manager_remaining_seconds': 0,
                'declaration_remaining_seconds': 0,
                'round_remaining_seconds': 0,
                'can_declare': False,
                'winning_side': '',
                'outcome_source': '',
                'spot_totals': {},
                'user_bets': [],
            }
        data = lr.get_timer_state(now=now)
        data.update({
            'round_id': lr.round_id,
            'round_db_id': lr.id,
            'game_type': lr.game_type,
            'betting_closed': False,
            'wait_remaining_seconds': data.get('declaration_remaining_seconds', 0),
            'winning_side': lr.winning_side,
            'outcome_source': lr.outcome_source,
            'betting_started_at': lr.betting_started_at.isoformat(),
            'betting_closes_at': lr.betting_closes_at.isoformat(),
            'declaration_deadline': lr.declaration_deadline.isoformat(),
            'round_ends_at': lr.round_ends_at.isoformat(),
        })

        if gt == AB:
            data['spot_totals'] = cls._ab_totals(lr)
            if user is not None and getattr(user, 'is_authenticated', False):
                from apps.games.andhra_bhar.models import AndhraBharGameRound
                data['user_bets'] = [
                    {
                        'bet_id': b.game_id,
                        'selection': b.selected_side,
                        'amount': float(b.bet_amount),
                        'result': b.result,
                        'status': b.game_status,
                    }
                    for b in AndhraBharGameRound.objects.filter(live_round=lr, user=user)
                ]
        elif gt == L7:
            data['spot_totals'] = cls._l7_totals(lr)
            if user is not None and getattr(user, 'is_authenticated', False):
                from apps.games.lucky_7.models import Lucky7Bet
                data['user_bets'] = [
                    {
                        'bet_id': b.bet_id,
                        'selection': b.bet_type,
                        'amount': float(b.bet_amount),
                        'result': b.result,
                        'status': b.win_status,
                    }
                    for b in Lucky7Bet.objects.filter(live_round=lr, user=user)
                ]
        elif gt == DT:
            data['spot_totals'] = cls._dt_totals(lr)
            if user is not None and getattr(user, 'is_authenticated', False):
                from apps.games.dragon_tiger.models import DragonTigerBet
                data['user_bets'] = [
                    {
                        'bet_id': b.id,
                        'selection': b.selection,
                        'amount': float(b.amount),
                        'result': lr.winning_side or 'PENDING',
                        'status': b.win_status,
                    }
                    for b in DragonTigerBet.objects.filter(round__live_round=lr, user=user)
                ]
        elif gt == TP:
            # Teen Patti runs on its legacy table flow, not the shared round.
            data['players'] = []
        return data

    @staticmethod
    def _ab_totals(lr) -> Dict[str, Dict[str, Any]]:
        from apps.games.andhra_bhar.models import AndhraBharGameRound
        out = {
            'ANDHRA': {'bets_count': 0, 'total_coins': 0.0},
            'BHAR': {'bets_count': 0, 'total_coins': 0.0},
        }
        for b in AndhraBharGameRound.objects.filter(live_round=lr):
            side = (b.selected_side or '').upper()
            if side in out:
                out[side]['bets_count'] += 1
                out[side]['total_coins'] += float(b.bet_amount or 0)
        return out

    @staticmethod
    def _l7_totals(lr) -> Dict[str, Dict[str, Any]]:
        from apps.games.lucky_7.models import Lucky7Bet
        out = {
            'BELOW_7': {'bets_count': 0, 'total_coins': 0.0},
            'ABOVE_7': {'bets_count': 0, 'total_coins': 0.0},
            'EXACT_7': {'bets_count': 0, 'total_coins': 0.0},
        }
        for b in Lucky7Bet.objects.filter(live_round=lr):
            side = (b.bet_type or '').upper()
            if side in out:
                out[side]['bets_count'] += 1
                out[side]['total_coins'] += float(b.bet_amount or 0)
        return out

    @staticmethod
    def _dt_totals(lr) -> Dict[str, Dict[str, Any]]:
        from apps.games.dragon_tiger.models import DragonTigerBet
        out = {
            'DRAGON': {'bets_count': 0, 'total_coins': 0.0},
            'TIGER': {'bets_count': 0, 'total_coins': 0.0},
            'TIE': {'bets_count': 0, 'total_coins': 0.0},
        }
        for b in DragonTigerBet.objects.filter(round__live_round=lr):
            side = (b.selection or '').upper()
            if side in out:
                out[side]['bets_count'] += 1
                out[side]['total_coins'] += float(b.amount or 0)
        return out

    # ------------------------------------------------------------------
    # Manager live list (kept for the legacy admin endpoint)
    # ------------------------------------------------------------------
    @classmethod
    def list_live_rounds(cls, limit: int = 50) -> list:
        now = timezone.now()
        cls.settle_if_due(now=now)
        rows = []
        for lr in (
            LiveGameRound.objects
            .filter(status__in=[
                LiveGameRound.Status.BETTING_OPEN,
                LiveGameRound.Status.DECLARATION,
                LiveGameRound.Status.COMPLETED,
            ], round_ends_at__gte=now - timezone.timedelta(seconds=30))
            .order_by('-betting_started_at')[:limit]
        ):
            state = lr.get_timer_state(now=now)
            rows.append({
                'id': lr.id,
                'game_type': lr.game_type,
                'round_id': lr.round_id,
                'status': lr.status,
                'winning_side': lr.winning_side or None,
                'outcome_source': lr.outcome_source or None,
                'remaining_seconds': state['declaration_remaining_seconds'],
                'phase': state['phase'],
                'can_declare': state['can_declare'],
                'betting_remaining_seconds': state['betting_remaining_seconds'],
                'manager_remaining_seconds': state['manager_remaining_seconds'],
                'round_remaining_seconds': state['round_remaining_seconds'],
                'betting_started_at': lr.betting_started_at.isoformat(),
            })
        return rows
