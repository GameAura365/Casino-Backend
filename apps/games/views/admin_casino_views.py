"""
Admin Casino Management Views across all 5 games:
- Dragon Tiger, Andar Bahar, Lucky 7, Teen Patti, Rummy.
Provides independent room inspection, active/completed rounds, user bets,
winners/losers, settlement status, room result declaration, and wallet transactions.
"""
import logging
from decimal import Decimal
from django.db.models import Sum
from rest_framework import status
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdminOrManagerRole
from apps.games.models import Game
from apps.games.services.result_control_service import GameResultControlService
from apps.games.dragon_tiger.models import DragonTigerRoom, DragonTigerRound, DragonTigerBet
from apps.games.andhra_bhar.models import AndhraBharGameRound
from apps.games.lucky_7.models import Lucky7Bet
from apps.games.teenpatti.models import TeenPattiRoom, TeenPattiRound, TeenPattiPlayer, TeenPattiSettlementLog
from apps.games.rummy.models import RummyRoom, RummyGameSession, RummyPlayerGame
from apps.wallets.models import WalletTransaction
from core.utils import standard_response

logger = logging.getLogger('apps.games')


def _normalize_game_type(raw: str) -> str:
    val = (raw or '').strip().upper().replace('-', '_').replace(' ', '_')
    aliases = {
        'DT': 'DRAGON_TIGER',
        'DRAGONTIGER': 'DRAGON_TIGER',
        'DRAGON_TIGER': 'DRAGON_TIGER',
        'AB': 'ANDHRA_BHAR',
        'ANDAR_BAHAR': 'ANDHRA_BHAR',
        'ANDHAR_BAHAR': 'ANDHRA_BHAR',
        'ANDHRA_BHAR': 'ANDHRA_BHAR',
        'LUCKY7': 'LUCKY_7',
        'LUCKY_7': 'LUCKY_7',
        'LUCKY_SEVEN': 'LUCKY_7',
        'TP': 'TEENPATTI',
        'TEEN_PATTI': 'TEENPATTI',
        'TEENPATTI': 'TEENPATTI',
        'RUMMY': 'RUMMY',
    }
    return aliases.get(val, val)


class AdminCasinoRoomListView(APIView):
    """GET /api/admin/casino/rooms/ - List every individual room across all 5 games."""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        game_filter = _normalize_game_type(request.query_params.get('game_type', ''))
        rooms = []

        if not game_filter or game_filter == 'DRAGON_TIGER':
            for r in DragonTigerRoom.objects.all().order_by('id'):
                total_bet = DragonTigerBet.objects.filter(round__room=r).aggregate(s=Sum('amount'))['s'] or Decimal('0')
                players_count = DragonTigerBet.objects.filter(round__room=r).values('user_id').distinct().count()
                rooms.append({
                    'game_type': 'DRAGON_TIGER',
                    'room_id': str(r.id),
                    'room_name': r.room_name,
                    'min_bet': float(r.min_bet),
                    'max_bet': float(r.max_bet),
                    'status': r.status,
                    'active_players_count': players_count,
                    'total_bet_amount': float(total_bet),
                })

        if not game_filter or game_filter == 'ANDHRA_BHAR':
            ab_game = Game.objects.filter(slug__in=['andhra_bhar', 'andhar-bahar', 'andar-bahar', 'andhra-bhar']).first()
            total_bet = AndhraBharGameRound.objects.aggregate(s=Sum('bet_amount'))['s'] or Decimal('0')
            players_count = AndhraBharGameRound.objects.values('user_id').distinct().count()
            rooms.append({
                'game_type': 'ANDHRA_BHAR',
                'room_id': str(ab_game.id if ab_game else 1),
                'room_name': ab_game.title if ab_game else 'Andar Bahar Table',
                'min_bet': float(ab_game.min_entry_coins if ab_game else 10),
                'max_bet': float(ab_game.max_entry_coins if ab_game else 50000),
                'status': 'ACTIVE' if (not ab_game or ab_game.is_active) else 'INACTIVE',
                'active_players_count': players_count,
                'total_bet_amount': float(total_bet),
            })

        if not game_filter or game_filter == 'LUCKY_7':
            l7_game = Game.objects.filter(slug__in=['lucky-7', 'lucky_7', 'lucky7']).first()
            total_bet = Lucky7Bet.objects.aggregate(s=Sum('bet_amount'))['s'] or Decimal('0')
            players_count = Lucky7Bet.objects.values('user_id').distinct().count()
            rooms.append({
                'game_type': 'LUCKY_7',
                'room_id': str(l7_game.id if l7_game else 1),
                'room_name': l7_game.title if l7_game else 'Lucky 7 Dice Table',
                'min_bet': float(l7_game.min_entry_coins if l7_game else 10),
                'max_bet': float(l7_game.max_entry_coins if l7_game else 50000),
                'status': 'ACTIVE' if (not l7_game or l7_game.is_active) else 'INACTIVE',
                'active_players_count': players_count,
                'total_bet_amount': float(total_bet),
            })

        if not game_filter or game_filter == 'TEENPATTI':
            for r in TeenPattiRoom.objects.all().order_by('id'):
                total_bet = TeenPattiRound.objects.filter(room=r).aggregate(s=Sum('pot_amount'))['s'] or Decimal('0')
                players_count = TeenPattiPlayer.objects.filter(room=r).values('user_id').distinct().count()
                rooms.append({
                    'game_type': 'TEENPATTI',
                    'room_id': str(r.id),
                    'room_name': f"{r.name} ({r.room_code})",
                    'min_bet': float(r.min_bet),
                    'max_bet': float(r.max_bet),
                    'status': r.status,
                    'active_players_count': players_count,
                    'total_bet_amount': float(total_bet),
                })

        if not game_filter or game_filter == 'RUMMY':
            for r in RummyRoom.objects.all().order_by('created_at'):
                total_bet = RummyGameSession.objects.filter(room=r).aggregate(s=Sum('pot_amount'))['s'] or Decimal('0')
                players_count = RummyPlayerGame.objects.filter(game__room=r).values('user_id').distinct().count()
                rooms.append({
                    'game_type': 'RUMMY',
                    'room_id': str(r.id),
                    'room_name': r.room_name,
                    'min_bet': float(r.min_bet),
                    'max_bet': float(r.max_bet),
                    'status': r.status,
                    'active_players_count': players_count,
                    'total_bet_amount': float(total_bet),
                })

        return standard_response(
            data={'rooms': rooms, 'count': len(rooms)},
            message='Admin casino rooms retrieved successfully.',
            status_code=status.HTTP_200_OK,
        )


class AdminCasinoRoomDetailView(APIView):
    """
    GET /api/admin/casino/rooms/<game_type>/<room_id>/
    Detailed room monitor: participating users, individual bets, total bet, rounds, winners/losers, settlement status.
    """
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request, game_type: str, room_id: str):
        gt = _normalize_game_type(game_type)
        participants = []
        rounds_data = []
        total_bet = Decimal('0.00')
        room_info = {'game_type': gt, 'room_id': room_id}

        if gt == 'DRAGON_TIGER':
            room = DragonTigerRoom.objects.filter(id=room_id).first()
            if not room:
                return standard_response(success=False, message='Dragon Tiger room not found.', status_code=status.HTTP_404_NOT_FOUND)
            room_info.update({'room_name': room.room_name, 'min_bet': float(room.min_bet), 'max_bet': float(room.max_bet), 'status': room.status})
            bets = DragonTigerBet.objects.filter(round__room=room).select_related('user', 'round').order_by('-created_at')[:50]
            total_bet = DragonTigerBet.objects.filter(round__room=room).aggregate(s=Sum('amount'))['s'] or Decimal('0')
            participants = [
                {
                    'user_id': b.user_id,
                    'username': b.user.username,
                    'round_id': b.round_id,
                    'selection': b.selection,
                    'bet_amount': float(b.amount),
                    'payout': float(b.payout),
                    'win_status': b.win_status,
                }
                for b in bets
            ]
            rounds = DragonTigerRound.objects.filter(room=room).order_by('-created_at')[:20]
            rounds_data = [
                {
                    'round_id': rd.id,
                    'round_number': rd.round_number,
                    'status': rd.status,
                    'result': rd.result,
                    'settlement_status': 'SETTLED' if rd.status == 'COMPLETED' else 'PENDING',
                }
                for rd in rounds
            ]

        elif gt == 'ANDHRA_BHAR':
            rounds = AndhraBharGameRound.objects.select_related('user').order_by('-created_at')[:30]
            total_bet = AndhraBharGameRound.objects.aggregate(s=Sum('bet_amount'))['s'] or Decimal('0')
            participants = [
                {
                    'user_id': r.user_id,
                    'username': r.user.username,
                    'round_id': r.game_id,
                    'selection': r.selected_side,
                    'bet_amount': float(r.bet_amount),
                    'payout': float(r.payout_amount),
                    'win_status': r.result,
                }
                for r in rounds
            ]
            rounds_data = [
                {
                    'round_id': r.game_id,
                    'status': r.game_status,
                    'result': r.result,
                    'winner': r.user.username if r.result == 'WIN' else ('BOT' if r.result == 'LOSS' else None),
                    'settlement_status': 'SETTLED' if r.game_status == 'COMPLETED' else 'PENDING',
                }
                for r in rounds
            ]

        elif gt == 'LUCKY_7':
            bets = Lucky7Bet.objects.select_related('user').order_by('-created_at')[:30]
            total_bet = Lucky7Bet.objects.aggregate(s=Sum('bet_amount'))['s'] or Decimal('0')
            participants = [
                {
                    'user_id': b.user_id,
                    'username': b.user.username,
                    'round_id': b.bet_id,
                    'selection': b.bet_type,
                    'bet_amount': float(b.bet_amount),
                    'payout': float(b.payout),
                    'win_status': b.win_status,
                }
                for b in bets
            ]
            rounds_data = [
                {
                    'round_id': b.bet_id,
                    'status': 'COMPLETED' if b.win_status in ('WIN', 'LOSS') else 'PENDING',
                    'result': b.result,
                    'dice_total': b.total,
                    'settlement_status': 'SETTLED' if b.win_status in ('WIN', 'LOSS') else 'PENDING',
                }
                for b in bets
            ]

        elif gt == 'TEENPATTI':
            room = TeenPattiRoom.objects.filter(id=room_id).first()
            if not room:
                return standard_response(success=False, message='Teen Patti room not found.', status_code=status.HTTP_404_NOT_FOUND)
            room_info.update({'room_name': room.name, 'room_code': room.room_code, 'min_bet': float(room.min_bet), 'max_bet': float(room.max_bet), 'status': room.status})
            total_bet = TeenPattiRound.objects.filter(room=room).aggregate(s=Sum('pot_amount'))['s'] or Decimal('0')
            players = TeenPattiPlayer.objects.filter(room=room).select_related('user', 'round').order_by('-created_at')[:50]
            participants = [
                {
                    'user_id': p.user_id,
                    'username': p.user.username,
                    'round_id': p.round_id,
                    'seat_number': p.seat_number,
                    'bet_amount': float(p.total_invested),
                    'status': p.status,
                }
                for p in players
            ]
            rounds = TeenPattiRound.objects.filter(room=room).select_related('winner_user').order_by('-created_at')[:20]
            rounds_data = [
                {
                    'round_id': rd.id,
                    'round_code': rd.round_code,
                    'status': rd.status,
                    'pot_amount': float(rd.pot_amount),
                    'winner': rd.winner_user.username if rd.winner_user else None,
                    'winning_hand': rd.winning_hand_name,
                    'settlement_status': 'SETTLED' if rd.status == 'COMPLETED' else 'PENDING',
                }
                for rd in rounds
            ]

        elif gt == 'RUMMY':
            room = RummyRoom.objects.filter(id=room_id).first()
            if not room:
                return standard_response(success=False, message='Rummy room not found.', status_code=status.HTTP_404_NOT_FOUND)
            room_info.update({'room_name': room.room_name, 'min_bet': float(room.min_bet), 'max_bet': float(room.max_bet), 'status': room.status})
            total_bet = RummyGameSession.objects.filter(room=room).aggregate(s=Sum('pot_amount'))['s'] or Decimal('0')
            players = RummyPlayerGame.objects.filter(game__room=room).select_related('user', 'game').order_by('-joined_at')[:50]
            participants = [
                {
                    'user_id': p.user_id,
                    'username': p.user.username,
                    'round_id': str(p.game_id),
                    'bet_amount': float(p.bet_amount),
                    'score': p.score,
                    'is_winner': p.is_winner,
                    'status': p.status,
                }
                for p in players
            ]
            sessions = RummyGameSession.objects.filter(room=room).select_related('winner').order_by('-created_at')[:20]
            rounds_data = [
                {
                    'round_id': str(s.id),
                    'status': s.status,
                    'pot_amount': float(s.pot_amount),
                    'winner': s.winner.username if s.winner else None,
                    'settlement_status': 'SETTLED' if s.is_settled else 'PENDING',
                }
                for s in sessions
            ]
        else:
            return standard_response(success=False, message=f"Unsupported game_type '{game_type}'.", status_code=status.HTTP_400_BAD_REQUEST)

        return standard_response(
            data={
                'room': room_info,
                'total_bet_amount': float(total_bet),
                'participants': participants,
                'rounds': rounds_data,
            },
            message='Admin room details retrieved successfully.',
            status_code=status.HTTP_200_OK,
        )


class AdminCasinoRoundListView(APIView):
    """GET /api/admin/casino/rounds/ - Active & completed rounds across all 5 games."""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        gt_filter = _normalize_game_type(request.query_params.get('game_type', ''))
        status_filter = (request.query_params.get('status') or '').strip().lower()
        rounds = []

        if not gt_filter or gt_filter == 'DRAGON_TIGER':
            qs = DragonTigerRound.objects.select_related('room').order_by('-created_at')[:30]
            for rd in qs:
                is_done = rd.status == 'COMPLETED'
                if status_filter == 'active' and is_done:
                    continue
                if status_filter == 'completed' and not is_done:
                    continue
                total_bet = DragonTigerBet.objects.filter(round=rd).aggregate(s=Sum('amount'))['s'] or Decimal('0')
                rounds.append({
                    'game_type': 'DRAGON_TIGER',
                    'room_id': str(rd.room_id),
                    'round_id': str(rd.id),
                    'status': rd.status,
                    'result': rd.result,
                    'total_bet': float(total_bet),
                    'settlement_status': 'SETTLED' if is_done else 'PENDING',
                })

        if not gt_filter or gt_filter == 'ANDHRA_BHAR':
            for rd in AndhraBharGameRound.objects.select_related('user').order_by('-created_at')[:30]:
                is_done = rd.game_status == 'COMPLETED'
                if status_filter == 'active' and is_done:
                    continue
                if status_filter == 'completed' and not is_done:
                    continue
                rounds.append({
                    'game_type': 'ANDHRA_BHAR',
                    'room_id': '1',
                    'round_id': rd.game_id,
                    'status': rd.game_status,
                    'result': rd.result,
                    'total_bet': float(rd.bet_amount),
                    'settlement_status': 'SETTLED' if is_done else 'PENDING',
                })

        if not gt_filter or gt_filter == 'LUCKY_7':
            for b in Lucky7Bet.objects.select_related('user').order_by('-created_at')[:30]:
                is_done = b.win_status in ('WIN', 'LOSS')
                if status_filter == 'active' and is_done:
                    continue
                if status_filter == 'completed' and not is_done:
                    continue
                rounds.append({
                    'game_type': 'LUCKY_7',
                    'room_id': '1',
                    'round_id': b.bet_id,
                    'status': 'COMPLETED' if is_done else 'ACTIVE',
                    'result': b.result or b.win_status,
                    'total_bet': float(b.bet_amount),
                    'settlement_status': 'SETTLED' if is_done else 'PENDING',
                })

        if not gt_filter or gt_filter == 'TEENPATTI':
            for rd in TeenPattiRound.objects.select_related('room', 'winner_user').order_by('-created_at')[:30]:
                is_done = rd.status == 'COMPLETED'
                if status_filter == 'active' and is_done:
                    continue
                if status_filter == 'completed' and not is_done:
                    continue
                rounds.append({
                    'game_type': 'TEENPATTI',
                    'room_id': str(rd.room_id),
                    'round_id': str(rd.id),
                    'status': rd.status,
                    'result': rd.winner_user.username if rd.winner_user else None,
                    'total_bet': float(rd.pot_amount),
                    'settlement_status': 'SETTLED' if is_done else 'PENDING',
                })

        if not gt_filter or gt_filter == 'RUMMY':
            for s in RummyGameSession.objects.select_related('room', 'winner').order_by('-created_at')[:30]:
                is_done = s.status == 'FINISHED'
                if status_filter == 'active' and is_done:
                    continue
                if status_filter == 'completed' and not is_done:
                    continue
                rounds.append({
                    'game_type': 'RUMMY',
                    'room_id': str(s.room_id),
                    'round_id': str(s.id),
                    'status': s.status,
                    'result': s.winner.username if s.winner else None,
                    'total_bet': float(s.pot_amount),
                    'settlement_status': 'SETTLED' if s.is_settled else 'PENDING',
                })

        return standard_response(
            data={'rounds': rounds, 'count': len(rounds)},
            message='Admin casino rounds retrieved successfully.',
            status_code=status.HTTP_200_OK,
        )


class AdminCasinoRoomDeclareView(APIView):
    """POST /api/admin/casino/rooms/<game_type>/<room_id>/declare/ - Admin declares result for a room/round."""
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request, game_type: str, room_id: str):
        gt = _normalize_game_type(game_type)
        round_id = str(request.data.get('round_id') or '').strip()
        winning_side = str(request.data.get('winning_side') or request.data.get('result') or '').strip()

        if not round_id or not winning_side:
            return standard_response(
                success=False,
                message='round_id and winning_side are required.',
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        try:
            if gt == 'DRAGON_TIGER':
                from apps.games.dragon_tiger.models import DragonTigerRound
                from apps.games.dragon_tiger.services import DragonTigerSyncService
                from apps.games.services.live_round_service import LiveRoundService

                dt_round = (
                    DragonTigerRound.objects.filter(id=int(round_id)).first()
                    if str(round_id).isdigit()
                    else DragonTigerRound.objects.filter(round_number=round_id).first()
                )
                if dt_round and dt_round.live_round_id is None:
                    snapshot = DragonTigerSyncService.declare_result(
                        admin_user=request.user,
                        room_id=int(room_id) if str(room_id).isdigit() else dt_round.room_id,
                        round_id=dt_round.id,
                        winning_side=winning_side,
                    )
                    logger.info(
                        "[ADMIN RESULT DECLARATION] admin=%s game=%s room=%s round=%s result=%s",
                        request.user.username, gt, room_id, round_id, snapshot['declared_result'],
                    )
                    return standard_response(
                        data={
                            'game_type': 'DRAGON_TIGER',
                            'room_id': room_id,
                            'round_id': str(snapshot['round_id']),
                            'admin_result': snapshot['declared_result'],
                            'status': 'DECLARED',
                            **snapshot,
                        },
                        message=f"Result '{snapshot['declared_result']}' declared for DRAGON_TIGER room {room_id} (#{snapshot['round_id']}).",
                        status_code=status.HTTP_200_OK,
                    )

                lr = LiveRoundService.declare('DRAGON_TIGER', round_id, winning_side, manager_user=request.user)
                logger.info(
                    "[ADMIN RESULT DECLARATION] admin=%s game=%s room=%s round=%s result=%s",
                    request.user.username, gt, room_id, lr.round_id, lr.winning_side,
                )
                return standard_response(
                    data={
                        'game_type': 'DRAGON_TIGER',
                        'room_id': room_id,
                        'round_id': lr.round_id,
                        'admin_result': lr.winning_side,
                        'status': 'DECLARED',
                        'outcome_source': lr.outcome_source,
                    },
                    message=f"Result '{lr.winning_side}' declared for DRAGON_TIGER room {room_id} (#{lr.round_id}).",
                    status_code=status.HTTP_200_OK,
                )

            override = GameResultControlService.admin_declare_result(
                admin_user=request.user,
                game_type=gt,
                round_id=round_id,
                winning_side=winning_side,
            )
            logger.info(
                "[ADMIN RESULT DECLARATION] admin=%s game=%s room=%s round=%s result=%s",
                request.user.username, gt, room_id, round_id, override.admin_result,
            )
            return standard_response(
                data={
                    'game_type': override.game_type,
                    'room_id': room_id,
                    'round_id': override.round_id,
                    'admin_result': override.admin_result,
                    'status': override.status,
                },
                message=f"Result '{override.admin_result}' declared for {override.game_type} room {room_id} (#{override.round_id}).",
                status_code=status.HTTP_200_OK,
            )
        except Exception as exc:
            msg = getattr(exc, 'message', None) or str(exc)
            return standard_response(
                success=False,
                message=msg,
                status_code=status.HTTP_400_BAD_REQUEST,
            )


class AdminCasinoLiveStateView(APIView):
    """GET /api/admin/casino/live-state/?room_id=&round_id= - Authoritative live sync state for Casino Manager."""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        from apps.games.dragon_tiger.services import DragonTigerSyncService
        room_id = request.query_params.get('room_id')
        round_id = request.query_params.get('round_id')
        data = DragonTigerSyncService.get_live_state(
            room_id=int(room_id) if room_id else None,
            round_id=int(round_id) if round_id else None,
        )
        return standard_response(
            data=data,
            message='Casino manager live state retrieved successfully.',
            status_code=status.HTTP_200_OK,
        )


class CasinoManagerGameListView(APIView):
    """
    GET /api/casino-manager/games/
    Returns all games along with Admin-created rooms, coin limits, and active/inactive status.
    """
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        from apps.games.services import GameService
        from apps.rooms.models import GameRoom
        from apps.rooms.services import AdminMatchRoomService, ensure_default_games

        ensure_default_games()
        games = GameService.get_all_games(
            status_filter=request.query_params.get('status'),
            game_type=request.query_params.get('game_type'),
            search_query=request.query_params.get('search'),
        )
        payload = []
        for g in games:
            rooms_qs = GameRoom.objects.filter(game=g).select_related('game', 'bot_config', 'created_by').order_by('-created_at')
            rooms_dto = [AdminMatchRoomService.format_match_dto(r) for r in rooms_qs]
            active_rooms = sum(1 for r in rooms_qs if r.is_active and r.status == GameRoom.Status.ACTIVE)
            payload.append({
                'id': str(g.id),
                'slug': g.slug,
                'title': g.title,
                'game_type': g.game_type,
                'category': g.get_game_type_display(),
                'min_entry_coins': float(g.min_entry_coins),
                'max_entry_coins': float(g.max_entry_coins),
                'minLimit': float(g.min_entry_coins),
                'maxLimit': float(g.max_entry_coins),
                'status': 'Active' if (g.is_active and g.status == Game.Status.ACTIVE) else 'Inactive',
                'backend_status': g.status,
                'is_active': g.is_active,
                'rooms_count': len(rooms_dto),
                'active_rooms_count': active_rooms,
                'rooms': rooms_dto,
            })

        return standard_response(
            data={'games': payload, 'count': len(payload)},
            message='Casino manager games retrieved successfully.',
            status_code=status.HTTP_200_OK,
        )


class CasinoManagerGameLimitsView(APIView):
    """
    PATCH/PUT/POST /api/casino-manager/games/<game_id_or_slug>/limits/
    Allows Casino Manager to set min/max coin limits on a game and propagates to rooms & User Panel.
    """
    permission_classes = [IsAdminOrManagerRole]

    def patch(self, request, game_id_or_slug: str):
        return self._update_limits(request, game_id_or_slug)

    def put(self, request, game_id_or_slug: str):
        return self._update_limits(request, game_id_or_slug)

    def post(self, request, game_id_or_slug: str):
        return self._update_limits(request, game_id_or_slug)

    def _update_limits(self, request, game_id_or_slug: str):
        from apps.games.services import GameService

        game = GameService.get_game_by_id_or_slug(game_id_or_slug)
        raw_min = (
            request.data.get('min_entry_coins')
            if request.data.get('min_entry_coins') is not None
            else (request.data.get('minLimit') if request.data.get('minLimit') is not None else request.data.get('min_bet'))
        )
        raw_max = (
            request.data.get('max_entry_coins')
            if request.data.get('max_entry_coins') is not None
            else (request.data.get('maxLimit') if request.data.get('maxLimit') is not None else request.data.get('max_bet'))
        )
        if raw_min is None or raw_max is None:
            return standard_response(
                success=False,
                message='minLimit and maxLimit (or min_entry_coins and max_entry_coins) are required.',
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        try:
            min_val = Decimal(str(raw_min))
            max_val = Decimal(str(raw_max))
        except Exception:
            return standard_response(
                success=False,
                message='Coin limits must be valid numbers.',
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        if min_val < Decimal('1'):
            return standard_response(
                success=False,
                message='Minimum limit must be at least 1 coin.',
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        if max_val <= min_val:
            return standard_response(
                success=False,
                message='Maximum limit must be greater than minimum limit.',
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        updated = GameService.update_game(game, {
            'min_entry_coins': min_val,
            'max_entry_coins': max_val,
        })
        return standard_response(
            data={
                'id': str(updated.id),
                'slug': updated.slug,
                'title': updated.title,
                'min_entry_coins': float(updated.min_entry_coins),
                'max_entry_coins': float(updated.max_entry_coins),
                'minLimit': float(updated.min_entry_coins),
                'maxLimit': float(updated.max_entry_coins),
                'status': 'Active' if (updated.is_active and updated.status == Game.Status.ACTIVE) else 'Inactive',
                'is_active': updated.is_active,
            },
            message=f"Updated coin limits for {updated.title} ({min_val} - {max_val}).",
            status_code=status.HTTP_200_OK,
        )


class CasinoManagerGameToggleStatusView(APIView):
    """
    POST/PATCH /api/casino-manager/games/<game_id_or_slug>/toggle-status/
    Allows Casino Manager to enable or disable a game (reflected immediately in User Panel).
    """
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request, game_id_or_slug: str):
        return self._toggle(request, game_id_or_slug)

    def patch(self, request, game_id_or_slug: str):
        return self._toggle(request, game_id_or_slug)

    def _toggle(self, request, game_id_or_slug: str):
        from apps.games.services import GameService

        game = GameService.get_game_by_id_or_slug(game_id_or_slug)
        raw_status = request.data.get('status')
        raw_active = request.data.get('is_active')
        updated = GameService.toggle_game_status(
            game=game,
            new_status=raw_status,
            is_active=raw_active,
        )
        return standard_response(
            data={
                'id': str(updated.id),
                'slug': updated.slug,
                'title': updated.title,
                'status': 'Active' if (updated.is_active and updated.status == Game.Status.ACTIVE) else 'Inactive',
                'backend_status': updated.status,
                'is_active': updated.is_active,
            },
            message=f"{updated.title} is now {'Active' if updated.is_active else 'Inactive'}.",
            status_code=status.HTTP_200_OK,
        )


class CasinoManagerRoomListView(APIView):
    """
    GET /api/casino-manager/rooms/
    Lists all Admin-created GameRooms for the Casino Manager portal.
    """
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        from apps.rooms.services import AdminMatchRoomService
        search = request.query_params.get('search', '')
        game_filter = request.query_params.get('game', '') or request.query_params.get('gameTitle', '')
        rooms = AdminMatchRoomService.list_matches(search=search, game_filter=game_filter)
        data = [AdminMatchRoomService.format_match_dto(r) for r in rooms]
        return standard_response(
            data={'rooms': data, 'count': len(data)},
            message='Casino manager rooms retrieved successfully.',
            status_code=status.HTTP_200_OK,
        )


class CasinoManagerLiveEnginesView(APIView):
    """
    GET /api/casino-manager/live-engines/
    Returns real-time server-synced Game Settings engines (Dragon Tiger, Andar Bahar,
    Lucky 7, Teen Patti, Rummy) with 2s start delay, 15s declare window, 20s user timer,
    side-wise spot totals, and individual user bets.
    """
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        from apps.games.services.casino_manager_live_service import CasinoManagerLiveEngineService
        engines = CasinoManagerLiveEngineService.get_live_engines()
        resp = standard_response(
            data={'engines': engines, 'count': len(engines)},
            message='Live game engine configurations retrieved successfully.',
            status_code=status.HTTP_200_OK,
        )
        resp['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        return resp


class CasinoManagerLiveEngineDeclareView(APIView):
    """
    POST /api/casino-manager/live-engines/<game_slug>/declare/
    Manager declares winning side during the 15-second declaration window (2s after start).
    """
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request, game_slug: str):
        from apps.games.services.casino_manager_live_service import CasinoManagerLiveEngineService
        winning_side = str(request.data.get('winning_side') or request.data.get('result') or '').strip()
        round_id = request.data.get('round_id')
        if not winning_side:
            return standard_response(
                success=False,
                message='winning_side is required.',
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        try:
            res = CasinoManagerLiveEngineService.declare_live_engine_result(
                manager_user=request.user,
                game_slug=game_slug,
                winning_side=winning_side,
                round_id=round_id,
            )
            return standard_response(
                data=res,
                message=f"Winner '{res['declared_winner']}' declared successfully.",
                status_code=status.HTTP_200_OK,
            )
        except Exception as exc:
            msg = getattr(exc, 'message', None) or str(exc)
            return standard_response(
                success=False,
                message=msg,
                status_code=status.HTTP_400_BAD_REQUEST,
            )


class AdminCasinoTransactionListView(APIView):
    """GET /api/admin/casino/transactions/ - Admin view of wallet transactions & game history."""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        user_id = request.query_params.get('user_id')
        category = request.query_params.get('category')
        qs = WalletTransaction.objects.select_related('user').order_by('-created_at')
        if user_id:
            qs = qs.filter(user_id=user_id)
        if category:
            qs = qs.filter(category=category.upper())

        txs = [
            {
                'id': str(t.id),
                'user_id': t.user_id,
                'username': t.user.username,
                'transaction_type': t.transaction_type,
                'category': t.category,
                'amount': float(t.amount),
                'balance_before': float(t.available_balance_before),
                'balance_after': float(t.available_balance_after),
                'reference_id': t.reference_id,
                'description': t.description,
                'created_at': t.created_at.isoformat(),
            }
            for t in qs[:50]
        ]
        return standard_response(
            data={'transactions': txs, 'count': len(txs)},
            message='Admin wallet transactions retrieved successfully.',
            status_code=status.HTTP_200_OK,
        )


class AdminCasinoAnalyticsView(APIView):
    """
    GET /api/admin/casino/analytics/?period=today|7d|30d
    Aggregates real per-game analytics (revenueCoins, betsCount, playerPayoutCoins, winRate, chartData)
    across Teen Patti, Andar Bahar, Lucky 7, Dragon Tiger, and Rummy.
    """
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        from datetime import timedelta
        from django.utils import timezone

        period = (request.query_params.get('period') or 'today').strip().lower()
        now = timezone.now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if period == '30d':
            days = 30
            since = today_start - timedelta(days=29)
        elif period == '7d':
            days = 7
            since = today_start - timedelta(days=6)
        else:
            period = 'today'
            days = 7
            since = today_start

        chart_since = today_start - timedelta(days=min(days, 7) - 1)
        day_labels = [
            (chart_since + timedelta(days=i)).date()
            for i in range(min(days, 7))
        ]

        def build_game_entry(name: str, rows: list):
            # rows: list of (created_at, bet_amt, payout_amt, is_win)
            period_rows = [r for r in rows if r[0] >= since]
            total_bet = sum((r[1] for r in period_rows), Decimal('0.00'))
            total_payout = sum((r[2] for r in period_rows), Decimal('0.00'))
            net_revenue = total_bet - total_payout
            bets_count = len(period_rows)
            wins_count = sum(1 for r in period_rows if r[3])
            win_rate = f"{(wins_count / bets_count * 100):.1f}%" if bets_count > 0 else "0.0%"

            day_map = {d: Decimal('0.00') for d in day_labels}
            for dt, bet_amt, payout_amt, _ in rows:
                d = dt.date()
                if d in day_map:
                    day_map[d] += (bet_amt - payout_amt)

            chart_data = [
                {'label': d.strftime('%d %b'), 'coins': float(day_map[d])}
                for d in day_labels
            ]
            return {
                'name': name,
                'revenueCoins': float(net_revenue),
                'totalBetCoins': float(total_bet),
                'betsCount': bets_count,
                'winsCount': wins_count,
                'playerPayoutCoins': float(total_payout),
                'winRate': win_rate,
                'chartData': chart_data,
            }

        # 1. Dragon Tiger
        dt_rows = [
            (b.created_at, b.amount or Decimal('0.00'), b.payout or Decimal('0.00'), b.win_status == 'win')
            for b in DragonTigerBet.objects.filter(created_at__gte=min(since, chart_since))
        ]

        # 2. Andar Bahar
        ab_rows = [
            (r.created_at, r.bet_amount or Decimal('0.00'), r.payout_amount or Decimal('0.00'), r.result == 'WIN')
            for r in AndhraBharGameRound.objects.filter(created_at__gte=min(since, chart_since))
        ]

        # 3. Lucky 7
        l7_rows = [
            (b.created_at, b.bet_amount or Decimal('0.00'), b.payout or Decimal('0.00'), b.win_status == 'WIN')
            for b in Lucky7Bet.objects.filter(created_at__gte=min(since, chart_since))
        ]

        # 4. Teen Patti
        tp_rows = []
        for rd in TeenPattiRound.objects.filter(created_at__gte=min(since, chart_since)):
            payout = Decimal('0.00')
            if rd.status == 'COMPLETED' and hasattr(rd, 'result'):
                try:
                    payout = rd.result.net_payout or Decimal('0.00')
                except Exception:
                    payout = Decimal('0.00')
            tp_rows.append((rd.created_at, rd.pot_amount or Decimal('0.00'), payout, rd.winner_user_id is not None))

        # 5. Rummy (sessions + table wallet transactions)
        rummy_rows = [
            (s.created_at, s.pot_amount or Decimal('0.00'), s.winning_amount or Decimal('0.00'), s.winner_id is not None)
            for s in RummyGameSession.objects.filter(created_at__gte=min(since, chart_since))
        ]
        # Also include Rummy Table buy-ins & wins from WalletTransaction
        for tx in WalletTransaction.objects.filter(
            created_at__gte=min(since, chart_since),
            reference_id__startswith='RUMMY-',
        ):
            if tx.category == WalletTransaction.Category.GAME_BET:
                rummy_rows.append((tx.created_at, tx.amount or Decimal('0.00'), Decimal('0.00'), False))
            elif tx.category == WalletTransaction.Category.GAME_WIN:
                rummy_rows.append((tx.created_at, Decimal('0.00'), tx.amount or Decimal('0.00'), True))

        games_payload = {
            'Teen Patti': build_game_entry('Teen Patti', tp_rows),
            'Andar Bahar': build_game_entry('Andar Bahar', ab_rows),
            'Lucky 7': build_game_entry('Lucky 7', l7_rows),
            'Dragon Tiger': build_game_entry('Dragon Tiger', dt_rows),
            'Rummy': build_game_entry('Rummy', rummy_rows),
        }

        from apps.wallets.services import WalletService
        from django.db.models import Q

        admin_wallet = WalletService.get_or_create_wallet(request.user)
        admin_txs = WalletTransaction.objects.filter(
            Q(user__role='ADMIN') | Q(user__is_superuser=True),
            transaction_type=WalletTransaction.TransactionType.CREDIT,
            created_at__gte=since,
        )
        admin_commission_total = admin_txs.filter(description__icontains='win commission').aggregate(s=Sum('amount'))['s'] or Decimal('0.00')
        admin_loss_total = admin_txs.filter(description__icontains='game loss revenue').aggregate(s=Sum('amount'))['s'] or Decimal('0.00')

        return standard_response(
            data={
                'period': period,
                'adminWalletCoins': float(admin_wallet.available_coins),
                'adminCommissionRevenue': float(admin_commission_total),
                'adminLossRevenue': float(admin_loss_total),
                'games': games_payload,
            },
            message='Admin game-by-game analytics retrieved successfully.',
            status_code=status.HTTP_200_OK,
        )

