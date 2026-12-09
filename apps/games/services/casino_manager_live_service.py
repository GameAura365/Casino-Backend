"""
Unified Casino Manager Live Engines Service.

Provides real-time synchronized round state across Dragon Tiger, Andar Bahar,
Lucky 7, Teen Patti and Rummy directly from MySQL.

Andar Bahar and Lucky 7 use the shared
:class:`~apps.games.models.LiveGameRound` cycle; Teen Patti and Rummy keep their
legacy table flow:

* ``t = 0``  Deal Now opens the round.
* ``t = 20`` Betting closes.
* ``t = 25`` Manager declaration deadline (auto-settle after this).
* ``t = 30`` Result stays on screen until here.

The manager panel receives the authoritative 25 second countdown plus the live
side/player stake totals so it can declare a winner before the deadline.
"""
import math
from datetime import timedelta
from typing import Any, Dict, List, Optional

from django.db import transaction
from django.utils import timezone

from apps.games.dragon_tiger.constants import (
    DEAL_NOW_COUNTDOWN_SECONDS,
    GAME_TIMER_SECONDS,
    MANAGER_DECLARE_WINDOW_SECONDS,
    DragonTigerRoundStatus,
    DragonTigerSelection,
)
from apps.games.dragon_tiger.models import DragonTigerBet, DragonTigerRoom, DragonTigerRound
from apps.games.dragon_tiger.services import DragonTigerSyncService
from apps.games.andhra_bhar.models import AndhraBharGameRound
from apps.games.lucky_7.models import Lucky7Bet
from apps.games.models import (
    AdminRoundOverride,
    LiveGameRound,
    BETTING_WINDOW_SECONDS,
    DECLARATION_WINDOW_SECONDS,
    ROUND_TOTAL_SECONDS,
)
from apps.games.services.live_round_service import LiveRoundService
from apps.games.models import Game
from apps.games.teenpatti.models import TeenPattiRoom
from apps.games.rummy.models import RummyRoom
from core.exceptions import EntityNotFoundException, ValidationException


WINNER_ALIAS_MAP = {
    'DRAGON_TIGER': {
        'dragon': 'DRAGON',
        'tiger': 'TIGER',
        'tie': 'TIE',
    },
    'ANDHRA_BHAR': {
        'andar': 'ANDHRA',
        'andhra': 'ANDHRA',
        'bahar': 'BHAR',
        'bhar': 'BHAR',
    },
    'LUCKY_7': {
        '7 down': 'BELOW_7',
        '7_down': 'BELOW_7',
        'below_7': 'BELOW_7',
        'below 7': 'BELOW_7',
        '7 up': 'ABOVE_7',
        '7_up': 'ABOVE_7',
        'above_7': 'ABOVE_7',
        'above 7': 'ABOVE_7',
        'exact 7': 'EXACT_7',
        'exact_7': 'EXACT_7',
        'lucky 7': 'EXACT_7',
    },
}

DISPLAY_WINNER_LABELS = {
    'DRAGON': 'Dragon',
    'TIGER': 'Tiger',
    'TIE': 'Tie',
    'ANDHRA': 'Andar',
    'BHAR': 'Bahar',
    'BELOW_7': '7 Down',
    'ABOVE_7': '7 Up',
    'EXACT_7': 'Exact 7',
}


def _compute_window_timing(started_at, now) -> Dict[str, Any]:
    """Legacy Dragon Tiger timing: 2s start delay, 15s manager window, 20s room timer."""
    elapsed = (now - started_at).total_seconds()
    user_rem = min(GAME_TIMER_SECONDS, max(0, math.ceil(GAME_TIMER_SECONDS - elapsed)))
    visible_in_manager = elapsed >= DEAL_NOW_COUNTDOWN_SECONDS
    declare_end_secs = DEAL_NOW_COUNTDOWN_SECONDS + MANAGER_DECLARE_WINDOW_SECONDS
    if elapsed < DEAL_NOW_COUNTDOWN_SECONDS:
        mgr_rem = MANAGER_DECLARE_WINDOW_SECONDS
    else:
        mgr_rem = min(
            MANAGER_DECLARE_WINDOW_SECONDS,
            max(0, math.ceil(declare_end_secs - elapsed)),
        )
    return {
        'elapsed': elapsed,
        'visible_in_manager': visible_in_manager,
        'user_remaining_seconds': user_rem,
        'manager_remaining_seconds': mgr_rem,
        'in_declare_window': visible_in_manager and mgr_rem > 0,
    }


class CasinoManagerLiveEngineService:
    """Aggregates live game state & handles Manager result declaration."""

    @classmethod
    def get_live_engines(cls) -> List[Dict[str, Any]]:
        now = timezone.now()
        # Lazily settle any shared round whose 25 second window has elapsed.
        LiveRoundService.settle_if_due(now=now)
        return [
            cls._build_dragon_tiger_engine(now),
            cls._build_teen_patti_engine(),
            cls._build_andar_bahar_engine(now),
            cls._build_rummy_engine(),
            cls._build_lucky_7_engine(now),
        ]

    @staticmethod
    def _get_game_bounds(slugs: List[str], default_min: float, default_max: float):
        g = Game.objects.filter(slug__in=slugs).first()
        if g:
            return float(g.min_entry_coins), float(g.max_entry_coins)
        return default_min, default_max

    # ------------------------------------------------------------------
    # Shared-round helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _shared_engine_defaults(game_id: str, title: str, round_label: str,
                                min_bet: float, max_bet: float):
        return {
            'kind': 'live',
            'id': game_id,
            'title': title,
            'phase': 'RESULT',
            'liveDurationSeconds': DECLARATION_WINDOW_SECONDS,
            'resultDurationSeconds': ROUND_TOTAL_SECONDS - DECLARATION_WINDOW_SECONDS,
            'initialSecondsLeft': 0,
            'secondsLeft': 0,
            'userSecondsLeft': 0,
            'userTotalSeconds': ROUND_TOTAL_SECONDS,
            'visibleInManager': True,
            'canDeclare': False,
            'roundId': round_label,
            'backendRoundId': None,
            'minBet': min_bet,
            'maxBet': max_bet,
            'spotBets': [],
            'userBets': [],
            'lastDeclaredWinner': None,
        }

    @classmethod
    def _build_andar_bahar_engine(cls, now) -> Dict[str, Any]:
        min_bet, max_bet = cls._get_game_bounds(['andar-bahar', 'andhar-bahar', 'andhra_bhar'], 10.0, 50000.0)
        lr = LiveRoundService.current_round('ANDHRA_BHAR', now=now)

        base = cls._shared_engine_defaults(
            'andar-bahar', 'Andar Bahar', '#AB-READY', min_bet, max_bet
        )
        base.update({
            'platformRakePercent': 2.5,
            'multipliers': [
                {'label': 'Andar', 'ratio': '1:1'},
                {'label': 'Bahar', 'ratio': '1:1'},
            ],
            'spotBets': [
                {'spot': 'Andar', 'betsCount': 0, 'totalCoins': 0.0},
                {'spot': 'Bahar', 'betsCount': 0, 'totalCoins': 0.0},
            ],
        })
        if not lr:
            return base

        state = lr.get_timer_state(now=now)
        base['roundId'] = lr.round_id
        base['backendRoundId'] = lr.round_id
        base['userSecondsLeft'] = state['betting_remaining_seconds']
        base['spotBets'] = cls._ab_spot_bets(lr)

        if lr.status == LiveGameRound.Status.COMPLETED:
            base['phase'] = 'RESULT'
            base['secondsLeft'] = 0
            base['canDeclare'] = False
            base['lastDeclaredWinner'] = DISPLAY_WINNER_LABELS.get(lr.winning_side, lr.winning_side or None)
        elif state['can_declare']:
            base['phase'] = 'LIVE'
            base['secondsLeft'] = state['declaration_remaining_seconds']
            base['canDeclare'] = True
        else:
            base['phase'] = 'RESULT'
            base['secondsLeft'] = 0
            base['canDeclare'] = False

        base['userBets'] = [
            {
                'userId': r.user_id,
                'username': r.user.username,
                'selection': DISPLAY_WINNER_LABELS.get((r.selected_side or '').upper(), r.selected_side),
                'amount': float(r.bet_amount or 0),
                'createdAt': r.created_at.isoformat(),
            }
            for r in AndhraBharGameRound.objects.filter(live_round=lr).select_related('user').order_by('created_at')
        ]
        return base

    @staticmethod
    def _ab_spot_bets(lr) -> List[Dict[str, Any]]:
        totals = {
            'ANDHRA': {'betsCount': 0, 'totalCoins': 0.0},
            'BHAR': {'betsCount': 0, 'totalCoins': 0.0},
        }
        for r in AndhraBharGameRound.objects.filter(live_round=lr):
            side = (r.selected_side or '').upper()
            if side in totals:
                totals[side]['betsCount'] += 1
                totals[side]['totalCoins'] += float(r.bet_amount or 0)
        return [
            {'spot': 'Andar', 'betsCount': totals['ANDHRA']['betsCount'], 'totalCoins': totals['ANDHRA']['totalCoins']},
            {'spot': 'Bahar', 'betsCount': totals['BHAR']['betsCount'], 'totalCoins': totals['BHAR']['totalCoins']},
        ]

    @classmethod
    def _build_lucky_7_engine(cls, now) -> Dict[str, Any]:
        min_bet, max_bet = cls._get_game_bounds(['lucky-7', 'lucky_7', 'lucky7'], 10.0, 50000.0)
        lr = LiveRoundService.current_round('LUCKY_7', now=now)

        base = cls._shared_engine_defaults(
            'lucky-7', 'Lucky 7', '#L7-READY', min_bet, max_bet
        )
        base.update({
            'platformRakePercent': 0,
            'multipliers': [
                {'label': '7 Down', 'ratio': '1:1'},
                {'label': '7 Up', 'ratio': '1:1'},
                {'label': 'Exact 7', 'ratio': '1:7'},
            ],
            'spotBets': [
                {'spot': '7 Down', 'betsCount': 0, 'totalCoins': 0.0},
                {'spot': '7 Up', 'betsCount': 0, 'totalCoins': 0.0},
                {'spot': 'Exact 7', 'betsCount': 0, 'totalCoins': 0.0},
            ],
        })
        if not lr:
            return base

        state = lr.get_timer_state(now=now)
        base['roundId'] = lr.round_id
        base['backendRoundId'] = lr.round_id
        base['userSecondsLeft'] = state['betting_remaining_seconds']
        base['spotBets'] = cls._l7_spot_bets(lr)

        if lr.status == LiveGameRound.Status.COMPLETED:
            base['phase'] = 'RESULT'
            base['secondsLeft'] = 0
            base['canDeclare'] = False
            base['lastDeclaredWinner'] = DISPLAY_WINNER_LABELS.get(lr.winning_side, lr.winning_side or None)
        elif state['can_declare']:
            base['phase'] = 'LIVE'
            base['secondsLeft'] = state['declaration_remaining_seconds']
            base['canDeclare'] = True
        else:
            base['phase'] = 'RESULT'
            base['secondsLeft'] = 0
            base['canDeclare'] = False

        base['userBets'] = [
            {
                'userId': b.user_id,
                'username': b.user.username,
                'selection': DISPLAY_WINNER_LABELS.get((b.bet_type or '').upper(), b.bet_type),
                'amount': float(b.bet_amount or 0),
                'createdAt': b.created_at.isoformat(),
            }
            for b in Lucky7Bet.objects.filter(live_round=lr).select_related('user').order_by('created_at')
        ]
        return base

    @staticmethod
    def _l7_spot_bets(lr) -> List[Dict[str, Any]]:
        totals = {
            'BELOW_7': {'betsCount': 0, 'totalCoins': 0.0},
            'ABOVE_7': {'betsCount': 0, 'totalCoins': 0.0},
            'EXACT_7': {'betsCount': 0, 'totalCoins': 0.0},
        }
        for b in Lucky7Bet.objects.filter(live_round=lr):
            side = (b.bet_type or '').upper()
            if side in totals:
                totals[side]['betsCount'] += 1
                totals[side]['totalCoins'] += float(b.bet_amount or 0)
        return [
            {'spot': '7 Down', 'betsCount': totals['BELOW_7']['betsCount'], 'totalCoins': totals['BELOW_7']['totalCoins']},
            {'spot': '7 Up', 'betsCount': totals['ABOVE_7']['betsCount'], 'totalCoins': totals['ABOVE_7']['totalCoins']},
            {'spot': 'Exact 7', 'betsCount': totals['EXACT_7']['betsCount'], 'totalCoins': totals['EXACT_7']['totalCoins']},
        ]

    @classmethod
    def _build_teen_patti_engine(cls) -> Dict[str, Any]:
        min_bet, max_bet = cls._get_game_bounds(['teen-patti', 'teen-patti-master', 'teenpatti'], 50.0, 25000.0)
        tp_room = TeenPattiRoom.objects.order_by('id').first()
        boot = float(tp_room.boot_amount) if tp_room else 100.0
        return {
            'kind': 'table',
            'id': 'teen-patti-master',
            'title': 'Teen Patti Master',
            'timerSeconds': 25,
            'minBet': min_bet,
            'maxBet': max_bet,
            'platformRakePercent': 5,
            'tableBootStake': boot,
            'multipliers': [{'label': 'Winner', 'ratio': '1:1'}],
        }

    @classmethod
    def _build_dragon_tiger_engine(cls, now) -> Dict[str, Any]:
        min_bet, max_bet = cls._get_game_bounds(['dragon-tiger', 'dragontiger', 'dragon_tiger'], 10.0, 50000.0)
        room = DragonTigerRoom.objects.order_by('id').first()
        if room:
            min_bet = float(room.min_bet)
            max_bet = float(room.max_bet)

        round_obj = None
        if room:
            # Prefer active DEALING round, else recent BETTING_OPEN with bets, else recent COMPLETED
            round_obj = (
                DragonTigerRound.objects
                .filter(room=room, status=DragonTigerRoundStatus.DEALING)
                .order_by('-deal_now_started_at', '-created_at')
                .first()
            )
            if not round_obj:
                open_round = (
                    DragonTigerRound.objects
                    .filter(room=room, status=DragonTigerRoundStatus.BETTING_OPEN)
                    .order_by('-created_at')
                    .first()
                )
                recent_done = (
                    DragonTigerRound.objects
                    .filter(
                        room=room,
                        status=DragonTigerRoundStatus.COMPLETED,
                        completed_at__gte=now - timedelta(seconds=8),
                    )
                    .order_by('-completed_at')
                    .first()
                )
                if open_round and DragonTigerBet.objects.filter(round=open_round).exists():
                    round_obj = open_round
                elif recent_done:
                    round_obj = recent_done
                else:
                    round_obj = open_round

        phase = 'RESULT'
        seconds_left = 0
        user_seconds_left = 0
        can_declare = False
        visible_in_manager = False
        round_label = '#DT-READY'
        round_db_id = None
        last_winner = None
        spot_bets = [
            {'spot': 'Dragon', 'betsCount': 0, 'totalCoins': 0.0},
            {'spot': 'Tiger', 'betsCount': 0, 'totalCoins': 0.0},
            {'spot': 'Tie', 'betsCount': 0, 'totalCoins': 0.0},
        ]
        user_bets: List[Dict[str, Any]] = []

        if room and round_obj:
            snap = DragonTigerSyncService.build_round_snapshot(room, round_obj, now=now)
            round_label = round_obj.round_number
            round_db_id = str(round_obj.id)
            visible_in_manager = bool(snap.get('visible_in_manager'))
            user_seconds_left = int(snap.get('user_remaining_seconds', 0))

            if round_obj.declared_result:
                last_winner = DISPLAY_WINNER_LABELS.get(round_obj.declared_result, round_obj.declared_result)
            elif round_obj.result and round_obj.result != 'PENDING':
                last_winner = DISPLAY_WINNER_LABELS.get(round_obj.result, round_obj.result)

            if round_obj.deal_now_started_at is not None and round_obj.status == DragonTigerRoundStatus.DEALING:
                if not visible_in_manager:
                    phase = 'RESULT'
                    seconds_left = 0
                    can_declare = False
                elif snap['can_declare_result']:
                    phase = 'LIVE'
                    seconds_left = int(snap['manager_remaining_seconds'])
                    can_declare = True
                else:
                    phase = 'RESULT'
                    seconds_left = user_seconds_left
                    can_declare = False
            elif round_obj.status == DragonTigerRoundStatus.COMPLETED:
                phase = 'RESULT'
                seconds_left = 0
                can_declare = False
                visible_in_manager = True

            if visible_in_manager or round_obj.status == DragonTigerRoundStatus.COMPLETED:
                spot_bets = [
                    {'spot': 'Dragon', 'betsCount': snap['dragon_bets'], 'totalCoins': snap['dragon_coins']},
                    {'spot': 'Tiger', 'betsCount': snap['tiger_bets'], 'totalCoins': snap['tiger_coins']},
                    {'spot': 'Tie', 'betsCount': snap['tie_bets'], 'totalCoins': snap['tie_coins']},
                ]
                user_bets = [
                    {
                        'userId': b['user_id'],
                        'username': b['username'],
                        'selection': DISPLAY_WINNER_LABELS.get(b['selection'], b['selection']),
                        'amount': b['amount'],
                        'createdAt': b['created_at'],
                    }
                    for b in snap.get('individual_bets', [])
                ]

        return {
            'kind': 'live',
            'id': 'dragon-tiger',
            'title': 'Dragon Tiger',
            'phase': phase,
            'liveDurationSeconds': MANAGER_DECLARE_WINDOW_SECONDS,
            'resultDurationSeconds': 5,
            'initialSecondsLeft': seconds_left,
            'secondsLeft': seconds_left,
            'userSecondsLeft': user_seconds_left,
            'userTotalSeconds': GAME_TIMER_SECONDS,
            'visibleInManager': visible_in_manager,
            'canDeclare': can_declare,
            'roundId': round_label,
            'backendRoundId': round_db_id,
            'roomId': str(room.id) if room else None,
            'minBet': min_bet,
            'maxBet': max_bet,
            'multipliers': [
                {'label': 'Dragon', 'ratio': '1:1'},
                {'label': 'Tiger', 'ratio': '1:1'},
                {'label': 'Tie', 'ratio': '1:8'},
            ],
            'spotBets': spot_bets,
            'userBets': user_bets,
            'lastDeclaredWinner': last_winner,
        }

    @classmethod
    def _build_rummy_engine(cls) -> Dict[str, Any]:
        min_bet, max_bet = cls._get_game_bounds(['rummy', 'rummy-101-pool', 'rummy-101'], 100.0, 10000.0)
        r_room = RummyRoom.objects.order_by('id').first()
        boot = float(r_room.min_bet) if r_room else 100.0
        return {
            'kind': 'table',
            'id': 'rummy-101-pool',
            'title': 'Rummy 101 Pool',
            'timerSeconds': 30,
            'minBet': min_bet,
            'maxBet': max_bet,
            'platformRakePercent': 15,
            'tableBootStake': boot,
            'multipliers': [{'label': 'Winner', 'ratio': 'Pool minus 15% Rake'}],
        }

    @classmethod
    @transaction.atomic
    def declare_live_engine_result(
        cls,
        manager_user,
        game_slug: str,
        winning_side: str,
        round_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        slug = (game_slug or '').strip().lower()
        side_raw = (winning_side or '').strip().lower()
        now = timezone.now()

        if slug in ('dragon-tiger', 'dragontiger', 'dragon_tiger'):
            gt = 'DRAGON_TIGER'
            canonical = WINNER_ALIAS_MAP[gt].get(side_raw) or side_raw.upper()
            if canonical not in (DragonTigerSelection.DRAGON, DragonTigerSelection.TIGER, DragonTigerSelection.TIE):
                raise ValidationException(message=f"Invalid winning side '{winning_side}' for Dragon Tiger.")
            rd = None
            if round_id and str(round_id).isdigit():
                rd = DragonTigerRound.objects.filter(id=int(round_id)).first()
            elif round_id:
                rd = DragonTigerRound.objects.filter(round_number=str(round_id)).first()
            if not rd:
                rd = (
                    DragonTigerRound.objects
                    .filter(status=DragonTigerRoundStatus.DEALING)
                    .order_by('-deal_now_started_at', '-created_at')
                    .first()
                )
            if not rd:
                raise EntityNotFoundException(message="No active Dragon Tiger round found to declare.")
            snap = DragonTigerSyncService.declare_result(
                admin_user=manager_user,
                room_id=rd.room_id,
                round_id=rd.id,
                winning_side=canonical,
            )
            return {
                'game_id': 'dragon-tiger',
                'round_id': rd.round_number,
                'declared_winner': DISPLAY_WINNER_LABELS.get(canonical, canonical),
                'canonical_result': canonical,
                'snapshot': snap,
            }

        if slug in ('andar-bahar', 'andhar-bahar', 'andhra_bhar', 'andhra-bhar'):
            gt = 'ANDHRA_BHAR'
            canonical = WINNER_ALIAS_MAP[gt].get(side_raw) or side_raw.upper()
            if canonical not in ('ANDHRA', 'BHAR'):
                raise ValidationException(message=f"Invalid winning side '{winning_side}' for Andar Bahar.")
            lr = LiveRoundService.declare(gt, round_id, canonical, manager_user=manager_user)
            return {
                'game_id': 'andar-bahar',
                'round_id': lr.round_id,
                'declared_winner': DISPLAY_WINNER_LABELS.get(canonical, canonical),
                'canonical_result': canonical,
                'outcome_source': lr.outcome_source,
            }

        if slug in ('lucky-7', 'lucky_7', 'lucky7'):
            gt = 'LUCKY_7'
            canonical = WINNER_ALIAS_MAP[gt].get(side_raw) or side_raw.upper()
            if canonical not in ('BELOW_7', 'ABOVE_7', 'EXACT_7'):
                raise ValidationException(message=f"Invalid winning side '{winning_side}' for Lucky 7.")
            lr = LiveRoundService.declare(gt, round_id, canonical, manager_user=manager_user)
            return {
                'game_id': 'lucky-7',
                'round_id': lr.round_id,
                'declared_winner': DISPLAY_WINNER_LABELS.get(canonical, canonical),
                'canonical_result': canonical,
                'outcome_source': lr.outcome_source,
            }

        raise ValidationException(message=f"Live result declaration not supported for '{game_slug}'.")
