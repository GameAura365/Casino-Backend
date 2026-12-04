"""
Unified Casino Manager Live Engines Service.
Provides real-time synchronized round state across Dragon Tiger, Andar Bahar, Lucky 7,
Teen Patti, and Rummy directly from MySQL:
- User Game Room Total Time: 20 seconds
- Manager Start Delay: 2 seconds after round start before appearing/opening in Manager Panel
- Manager Declaration Window: 15 seconds (t = 2s .. 17s)
- Side-wise live bet coin totals & individual user bets
- Manager result declaration persisted to DB and returned to User Portal
"""
import math
from datetime import timedelta
from decimal import Decimal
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
from apps.games.models import AdminRoundOverride, Game
from apps.games.services.result_control_service import GameResultControlService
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
    """Compute 2s start delay, 15s manager window, and 20s user room timer."""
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
    def _build_andar_bahar_engine(cls, now) -> Dict[str, Any]:
        min_bet, max_bet = cls._get_game_bounds(['andar-bahar', 'andhar-bahar', 'andhra_bhar'], 10.0, 50000.0)
        cutoff = now - timedelta(seconds=GAME_TIMER_SECONDS + 5)
        active_rounds = list(
            AndhraBharGameRound.objects
            .filter(game_status='STARTED', created_at__gte=cutoff)
            .select_related('user')
            .order_by('-created_at')
        )
        recent_completed = None
        if not active_rounds:
            recent_completed = (
                AndhraBharGameRound.objects
                .filter(game_status='COMPLETED', updated_at__gte=now - timedelta(seconds=10))
                .select_related('user')
                .order_by('-updated_at')
                .first()
            )

        phase = 'RESULT'
        seconds_left = 0
        user_seconds_left = 0
        can_declare = False
        visible_in_manager = False
        round_label = '#AB-READY'
        backend_round_id = None
        last_winner = None
        spot_map = {'ANDHRA': {'count': 0, 'coins': 0.0}, 'BHAR': {'count': 0, 'coins': 0.0}}
        user_bets: List[Dict[str, Any]] = []

        if active_rounds:
            anchor = active_rounds[0]
            round_label = anchor.game_id
            backend_round_id = anchor.game_id
            timing = _compute_window_timing(anchor.created_at, now)
            visible_in_manager = timing['visible_in_manager']
            user_seconds_left = timing['user_remaining_seconds']

            override = AdminRoundOverride.objects.filter(game_type='ANDHRA_BHAR', round_id=anchor.game_id).first()
            if override and override.admin_result:
                last_winner = DISPLAY_WINNER_LABELS.get(override.admin_result, override.admin_result)

            if visible_in_manager:
                if timing['in_declare_window'] and not last_winner:
                    phase = 'LIVE'
                    seconds_left = timing['manager_remaining_seconds']
                    can_declare = True
                else:
                    phase = 'RESULT'
                    seconds_left = user_seconds_left
                    can_declare = False

                for rd in active_rounds:
                    side = (rd.selected_side or '').upper()
                    if side in spot_map:
                        spot_map[side]['count'] += 1
                        spot_map[side]['coins'] += float(rd.bet_amount or 0)
                    user_bets.append({
                        'userId': rd.user_id,
                        'username': rd.user.username,
                        'selection': DISPLAY_WINNER_LABELS.get(side, side),
                        'amount': float(rd.bet_amount or 0),
                        'createdAt': rd.created_at.isoformat(),
                    })
        elif recent_completed:
            round_label = recent_completed.game_id
            backend_round_id = recent_completed.game_id
            visible_in_manager = True
            win_side = recent_completed.selected_side if recent_completed.result == 'WIN' else (
                'BHAR' if recent_completed.selected_side == 'ANDHRA' else 'ANDHRA'
            )
            last_winner = DISPLAY_WINNER_LABELS.get(win_side, win_side)

        return {
            'kind': 'live',
            'id': 'andar-bahar',
            'title': 'Andar Bahar',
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
            'backendRoundId': backend_round_id,
            'minBet': min_bet,
            'maxBet': max_bet,
            'platformRakePercent': 2.5,
            'multipliers': [
                {'label': 'Andar', 'ratio': '1:1'},
                {'label': 'Bahar', 'ratio': '1:1'},
            ],
            'spotBets': [
                {'spot': 'Andar', 'betsCount': spot_map['ANDHRA']['count'], 'totalCoins': spot_map['ANDHRA']['coins']},
                {'spot': 'Bahar', 'betsCount': spot_map['BHAR']['count'], 'totalCoins': spot_map['BHAR']['coins']},
            ],
            'userBets': user_bets,
            'lastDeclaredWinner': last_winner,
        }

    @classmethod
    def _build_lucky_7_engine(cls, now) -> Dict[str, Any]:
        min_bet, max_bet = cls._get_game_bounds(['lucky-7', 'lucky_7', 'lucky7'], 10.0, 50000.0)
        cutoff = now - timedelta(seconds=GAME_TIMER_SECONDS + 5)
        pending_bets = list(
            Lucky7Bet.objects
            .filter(win_status='PENDING', created_at__gte=cutoff)
            .select_related('user')
            .order_by('-created_at')
        )
        recent_done = None
        if not pending_bets:
            recent_done = (
                Lucky7Bet.objects
                .filter(win_status__in=['WIN', 'LOSS'], updated_at__gte=now - timedelta(seconds=10))
                .select_related('user')
                .order_by('-updated_at')
                .first()
            )

        phase = 'RESULT'
        seconds_left = 0
        user_seconds_left = 0
        can_declare = False
        visible_in_manager = False
        round_label = '#L7-READY'
        backend_round_id = None
        last_winner = None
        spot_map = {
            'BELOW_7': {'count': 0, 'coins': 0.0},
            'ABOVE_7': {'count': 0, 'coins': 0.0},
            'EXACT_7': {'count': 0, 'coins': 0.0},
        }
        user_bets: List[Dict[str, Any]] = []

        if pending_bets:
            anchor = pending_bets[0]
            round_label = anchor.bet_id
            backend_round_id = anchor.bet_id
            timing = _compute_window_timing(anchor.created_at, now)
            visible_in_manager = timing['visible_in_manager']
            user_seconds_left = timing['user_remaining_seconds']

            override = AdminRoundOverride.objects.filter(game_type='LUCKY_7', round_id=anchor.bet_id).first()
            if override and override.admin_result:
                last_winner = DISPLAY_WINNER_LABELS.get(override.admin_result, override.admin_result)

            if visible_in_manager:
                if timing['in_declare_window'] and not last_winner:
                    phase = 'LIVE'
                    seconds_left = timing['manager_remaining_seconds']
                    can_declare = True
                else:
                    phase = 'RESULT'
                    seconds_left = user_seconds_left
                    can_declare = False

                for b in pending_bets:
                    side = (b.bet_type or '').upper()
                    if side in spot_map:
                        spot_map[side]['count'] += 1
                        spot_map[side]['coins'] += float(b.bet_amount or 0)
                    user_bets.append({
                        'userId': b.user_id,
                        'username': b.user.username,
                        'selection': DISPLAY_WINNER_LABELS.get(side, side),
                        'amount': float(b.bet_amount or 0),
                        'createdAt': b.created_at.isoformat(),
                    })
        elif recent_done:
            round_label = recent_done.bet_id
            backend_round_id = recent_done.bet_id
            visible_in_manager = True
            last_winner = DISPLAY_WINNER_LABELS.get(recent_done.result, recent_done.result or None)

        return {
            'kind': 'live',
            'id': 'lucky-7',
            'title': 'Lucky 7',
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
            'backendRoundId': backend_round_id,
            'minBet': min_bet,
            'maxBet': max_bet,
            'platformRakePercent': 0,
            'multipliers': [
                {'label': '7 Down', 'ratio': '1:1'},
                {'label': '7 Up', 'ratio': '1:1'},
                {'label': 'Exact 7', 'ratio': '1:7'},
            ],
            'spotBets': [
                {'spot': '7 Down', 'betsCount': spot_map['BELOW_7']['count'], 'totalCoins': spot_map['BELOW_7']['coins']},
                {'spot': '7 Up', 'betsCount': spot_map['ABOVE_7']['count'], 'totalCoins': spot_map['ABOVE_7']['coins']},
                {'spot': 'Exact 7', 'betsCount': spot_map['EXACT_7']['count'], 'totalCoins': spot_map['EXACT_7']['coins']},
            ],
            'userBets': user_bets,
            'lastDeclaredWinner': last_winner,
        }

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
            cutoff = now - timedelta(seconds=GAME_TIMER_SECONDS + 5)
            active_rounds = list(
                AndhraBharGameRound.objects
                .filter(game_status='STARTED', created_at__gte=cutoff)
                .order_by('-created_at')
            )
            if round_id:
                matching = [r for r in active_rounds if r.game_id == str(round_id)]
                if matching:
                    active_rounds = matching
            if not active_rounds:
                raise EntityNotFoundException(message="No active Andar Bahar round found to declare.")

            timing = _compute_window_timing(active_rounds[0].created_at, now)
            if not timing['visible_in_manager']:
                raise ValidationException(message="Round opens for declaration 2 seconds after start.")
            if not timing['in_declare_window']:
                raise ValidationException(message="Manager 15-second declaration window has closed.")

            for rd in active_rounds:
                GameResultControlService.admin_declare_result(
                    admin_user=manager_user,
                    game_type=gt,
                    round_id=rd.game_id,
                    winning_side=canonical,
                )
            return {
                'game_id': 'andar-bahar',
                'round_id': active_rounds[0].game_id,
                'declared_winner': DISPLAY_WINNER_LABELS.get(canonical, canonical),
                'canonical_result': canonical,
            }

        if slug in ('lucky-7', 'lucky_7', 'lucky7'):
            gt = 'LUCKY_7'
            canonical = WINNER_ALIAS_MAP[gt].get(side_raw) or side_raw.upper()
            if canonical not in ('BELOW_7', 'ABOVE_7', 'EXACT_7'):
                raise ValidationException(message=f"Invalid winning side '{winning_side}' for Lucky 7.")
            cutoff = now - timedelta(seconds=GAME_TIMER_SECONDS + 5)
            pending_bets = list(
                Lucky7Bet.objects
                .filter(win_status='PENDING', created_at__gte=cutoff)
                .order_by('-created_at')
            )
            if not pending_bets:
                raise EntityNotFoundException(message="No active Lucky 7 round found to declare.")

            timing = _compute_window_timing(pending_bets[0].created_at, now)
            if not timing['visible_in_manager']:
                raise ValidationException(message="Round opens for declaration 2 seconds after start.")
            if not timing['in_declare_window']:
                raise ValidationException(message="Manager 15-second declaration window has closed.")

            for b in pending_bets:
                GameResultControlService.admin_declare_result(
                    admin_user=manager_user,
                    game_type=gt,
                    round_id=b.bet_id,
                    winning_side=canonical,
                )
            return {
                'game_id': 'lucky-7',
                'round_id': pending_bets[0].bet_id,
                'declared_winner': DISPLAY_WINNER_LABELS.get(canonical, canonical),
                'canonical_result': canonical,
            }

        raise ValidationException(message=f"Live result declaration not supported for '{game_slug}'.")

