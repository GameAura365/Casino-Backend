"""
Rummy Wallet Views:
- GET /api/wallet/balance
- GET /api/wallet/history
- POST /api/rummy/table/buy-in/
- GET  /api/rummy/table/status/
- POST /api/rummy/table/settle-win/
- POST /api/rummy/table/action/

All wallet-mutating Rummy endpoints require an authenticated caller. The wallet
owner is ALWAYS derived from the JWT (`request.user`); callers may never supply
a username/mobile number to act on someone else's wallet.

The table endpoints are backed by a real RummyGameSession so that coins only
move through server-side settlement: a declaration is accepted only when it is
a valid 13-card Rummy hand, and losing/forfeited rounds close the session.
"""
from decimal import Decimal
from rest_framework import status
from rest_framework.response import Response
from apps.games.rummy.models import RummyGameSession, RummyPlayerGame, RummyRoom
from apps.games.rummy.repositories import (
    RummyGameRepository,
    RummyWalletRepository,
)
from apps.games.rummy.serializers import RummyWalletTransactionSerializer
from apps.games.rummy.services import (
    RummyPatternService,
    RummyRoomService,
    RummySettlementService,
    RummyValidatorService,
)
from apps.games.services.game_config_guard import GameConfigGuard
from apps.wallets.services import WalletService
from .base import RummyBaseAPIView


TABLE_ROOM_NAME = 'Rummy Public Table'


def _authenticated_user_or_none(request):
    """Return the JWT-authenticated user, never a client-supplied identity."""
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated:
        return user
    return None


def _resolve_table_room() -> RummyRoom:
    """Return the shared real-money Rummy table, creating it on first use.

    Every table buy-in joins this single room. A lone human still plays a
    normal 6-seat table: the other seats are the client-simulated bots, so one
    player is always ``ready``.
    """
    room, _ = RummyRoom.objects.get_or_create(
        room_name=TABLE_ROOM_NAME,
        defaults={
            'min_bet': Decimal('1.00'),
            'max_bet': Decimal('1000000.00'),
            'min_players': 2,
            'max_players': 6,
            'commission_rate': Decimal('0.1000'),
            'turn_seconds': 30,
        },
    )
    return room


def _effective_table_pot_and_prize(game: RummyGameSession, players) -> tuple[Decimal, Decimal, Decimal]:
    """Return ``(effective_pot, commission_amount, prize_pool)`` for the table."""
    total_seats = (
        max(1, game.room.max_players or 6)
        if len(players) == 1 and game.room.room_name == TABLE_ROOM_NAME
        else max(len(players), 1)
    )
    if len(players) == 1 and game.room.room_name == TABLE_ROOM_NAME and not game.is_settled:
        stake = players[0].bet_amount or Decimal('0.00')
        effective_pot = (stake * Decimal(str(total_seats))).quantize(Decimal('0.01'))
    else:
        effective_pot = Decimal(str(game.pot_amount or '0.00')).quantize(Decimal('0.01'))

    commission_rate = Decimal(str(game.room.commission_rate or '0.1000'))
    commission = (effective_pot * commission_rate).quantize(Decimal('0.01'))
    prize_pool = (effective_pot - commission).quantize(Decimal('0.01'))
    return effective_pot, commission, prize_pool


def _table_payload(game: RummyGameSession, players) -> dict:
    humans = [p for p in players if not getattr(p.user, 'is_bot', False)]
    # Never run a 1-player room: a single seated human plays with bot opponents
    # (at least 1 active bot, filling remaining seats up to max_players).
    bot_seats_count = max(1, (game.room.max_players or 6) - len(players)) if len(players) == 1 else 0
    total_seated = len(players) + bot_seats_count
    effective_pot, _, prize_pool = _effective_table_pot_and_prize(game, players)
    match_plan = RummyPatternService.get_round_plan(game)
    return {
        'game_id': str(game.id),
        'room_id': str(game.room_id),
        'status': game.status,
        'pot_amount': str(game.pot_amount),
        'effective_pot_amount': str(effective_pot),
        'prize_pool': str(prize_pool),
        'commission_rate': str(game.room.commission_rate),
        'players_count': total_seated if len(players) >= 1 else 0,
        'human_count': len(humans),
        'bots_count': bot_seats_count,
        'min_players': max(2, game.room.min_players),
        'max_players': game.room.max_players,
        # Ready only when at least 2 total players (human + >=1 bot or >=2 humans) sit at table.
        'ready': total_seated >= 2 and len(players) >= 1,
        'scheduled_winner': match_plan.get('scheduled_winner'),
        'match_plan': match_plan,
        'players': [
            {
                'user_id': p.user_id,
                'username': p.user.username,
                'seat_index': p.seat_index,
                'status': p.status,
                'is_bot': bool(getattr(p.user, 'is_bot', False)),
            }
            for p in players
        ],
    }


def _active_table_player(user, game_id=None):
    """Locate the caller's current table game and seat.

    ``game_id`` is honoured when supplied. Otherwise the caller's latest
    waiting/active seat in the shared table room is used, so older clients
    that only send ``round_id`` keep working.
    """
    if game_id:
        game = RummyGameRepository.get_session(game_id)
        return game, RummyGameRepository.get_player(game, user)

    seat = (
        RummyPlayerGame.objects
        .select_related('game', 'game__room')
        .filter(
            user=user,
            game__room=_resolve_table_room(),
            game__status__in=[
                RummyGameSession.Status.WAITING,
                RummyGameSession.Status.ACTIVE,
            ],
        )
        .order_by('-joined_at')
        .first()
    )
    if seat is None:
        return None, None
    return seat.game, seat


def _validate_declaration_payload(request, game):
    """Normalise and server-validate a declaration from the request.

    Accepts either explicit ``groups`` or a flat ``hand`` of 13 cards. Returns
    ``(validation, error_message)``.
    """
    groups = request.data.get('groups')
    hand = request.data.get('hand')

    if groups:
        if not isinstance(groups, list) or not all(isinstance(g, list) for g in groups):
            return None, 'groups must be a list of card groups.'
        normalised_groups = [
            [str(c).strip().upper() for c in group] for group in groups
        ]
        flat_hand = [card for group in normalised_groups for card in group]
    elif hand:
        if not isinstance(hand, list):
            return None, 'hand must be a list of 13 cards.'
        normalised_groups = None
        flat_hand = [str(c).strip().upper() for c in hand]
    else:
        return None, 'A declaration must include the 13-card hand.'

    wild_joker = str(
        request.data.get('wild_joker') or game.wild_joker or ''
    ).strip().upper()
    if not wild_joker:
        return None, 'wild_joker is required to validate a declaration.'

    try:
        validation = RummyValidatorService.validate_declaration(
            flat_hand,
            wild_joker,
            groups=normalised_groups,
        )
    except ValueError as exc:
        return None, f'Invalid card in declaration: {exc}'
    return validation, None


def _settle_declaration(game: RummyGameSession, user, validation) -> dict:
    players = RummyGameRepository.get_players(game)
    player = next((p for p in players if p.user_id == user.id), None)
    if player is not None:
        player.status = RummyPlayerGame.Status.DECLARED
        player.save(update_fields=['status'])

    # In a solo-vs-bots table (`Rummy Public Table` with 1 human + simulated bot
    # seats), include the matched bot stakes in the table pot before settling so
    # winning pays the full 6-seat table prize pool minus commission rather than
    # paying less than the player's own entry stake.
    if (
        not game.is_settled
        and len(players) == 1
        and game.room.room_name == TABLE_ROOM_NAME
    ):
        effective_pot, _, _ = _effective_table_pot_and_prize(game, players)
        if effective_pot > game.pot_amount:
            game.pot_amount = effective_pot
            game.save(update_fields=['pot_amount', 'updated_at'])

    return RummySettlementService.settle_game(game.id, user)


class RummyWalletBalanceView(RummyBaseAPIView):
    """GET /api/wallet/balance"""

    def get(self, request):
        data = RummyWalletRepository.get_balance(request.user)
        return Response({'success': True, 'data': data}, status=status.HTTP_200_OK)


class RummyWalletHistoryView(RummyBaseAPIView):
    """GET /api/wallet/history"""

    def get(self, request):
        limit = min(int(request.query_params.get('limit', 50)), 200)
        txs = RummyWalletRepository.get_history(request.user, limit=limit)
        return Response({
            'success': True,
            'transactions': RummyWalletTransactionSerializer(txs, many=True).data,
        }, status=status.HTTP_200_OK)


class RummyTableBuyInView(RummyBaseAPIView):
    """POST /api/rummy/table/buy-in/: Join the real table and reserve the stake.

    The player is seated in a real RummyGameSession. The remaining seats are
    backed by the bots the client draws, so a single human can start a round
    immediately; buy-in is still idempotent so a retry never double-debits.
    """

    def post(self, request):
        req_user = _authenticated_user_or_none(request)
        if req_user is None:
            return Response({'success': False, 'message': 'Authentication credentials were not provided.'}, status=status.HTTP_401_UNAUTHORIZED)

        amount_raw = request.data.get('bet_amount') or request.data.get('amount')
        round_id = str(request.data.get('round_id') or '').strip()
        try:
            amount = Decimal(str(amount_raw))
        except Exception:
            return Response({'success': False, 'message': 'Invalid bet_amount.'}, status=status.HTTP_400_BAD_REQUEST)

        if amount <= Decimal('0.00'):
            return Response({'success': False, 'message': 'Bet amount must be greater than zero.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            GameConfigGuard.validate_game_bet('rummy', amount)
        except Exception as exc:
            return Response({'success': False, 'message': getattr(exc, 'message', str(exc))}, status=status.HTTP_400_BAD_REQUEST)

        room = _resolve_table_room()
        if amount < room.min_bet or amount > room.max_bet:
            return Response({
                'success': False,
                'message': f"Bet amount must be between {room.min_bet} and {room.max_bet} coins.",
            }, status=status.HTTP_400_BAD_REQUEST)

        previous_game_id = str(request.data.get('previous_game_id') or '').strip()
        if previous_game_id:
            prev_seat = (
                RummyPlayerGame.objects
                .select_related('game', 'game__room')
                .filter(
                    user=req_user,
                    game_id=previous_game_id,
                    game__room=room,
                    game__is_settled=False,
                    game__status__in=[
                        RummyGameSession.Status.WAITING,
                        RummyGameSession.Status.ACTIVE,
                    ],
                )
                .first()
            )
            if prev_seat is not None and RummyPlayerGame.objects.filter(game_id=previous_game_id).count() == 1:
                RummySettlementService.settle_game(prev_seat.game_id, None)

        # Idempotent resume: a retried buy-in must not debit the same user twice.
        existing = (
            RummyPlayerGame.objects
            .select_related('game', 'game__room')
            .filter(user=req_user, game__room=room, game__status=RummyGameSession.Status.WAITING)
            .order_by('-joined_at')
            .first()
        )
        if existing:
            game = existing.game
            RummyPatternService.assign_round_plan(game, user=req_user, bet_amount=existing.bet_amount)
            players = RummyGameRepository.get_players(game)
            wallet = WalletService.get_or_create_wallet(req_user)
            return Response({
                'success': True,
                'data': {
                    'round_id': round_id or f"RUMMY-BUYIN-{req_user.id}",
                    'bet_amount': str(existing.bet_amount),
                    'wallet_balance': float(wallet.available_coins),
                    'already_joined': True,
                    **_table_payload(game, players),
                },
            }, status=status.HTTP_200_OK)

        wallet = WalletService.get_or_create_wallet(req_user)
        if amount > wallet.available_coins:
            return Response({
                'success': False,
                'message': (
                    f"Insufficient coins. Your available Rummy balance is "
                    f"{wallet.available_coins} coins, but this table requires {amount} coins."
                ),
                'data': {'available_coins': str(wallet.available_coins), 'required_coins': str(amount)},
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            result = RummyRoomService.join_room(req_user, room.id, amount)
        except Exception as exc:
            return Response({
                'success': False,
                'message': getattr(exc, 'message', str(exc)),
            }, status=getattr(exc, 'http_status', status.HTTP_400_BAD_REQUEST))

        game = RummyGameRepository.get_session(result['game_id'])
        RummyPatternService.assign_round_plan(game, user=req_user, bet_amount=amount)
        players = RummyGameRepository.get_players(game)
        wallet = WalletService.get_or_create_wallet(req_user)
        return Response({
            'success': True,
            'data': {
                'round_id': round_id or str(game.id),
                'bet_amount': str(amount),
                'wallet_balance': float(wallet.available_coins),
                **_table_payload(game, players),
            },
        }, status=status.HTTP_200_OK)


class RummyTableStatusView(RummyBaseAPIView):
    """GET /api/rummy/table/status/?game_id=... : Inspect the current table."""

    def get(self, request):
        game_id = request.query_params.get('game_id')
        if not game_id:
            return Response({'success': False, 'message': 'game_id is required.'}, status=status.HTTP_400_BAD_REQUEST)
        game = RummyGameRepository.get_session(game_id)
        players = RummyGameRepository.get_players(game)
        return Response({
            'success': True,
            'data': _table_payload(game, players),
        }, status=status.HTTP_200_OK)


class RummyTableSettleWinView(RummyBaseAPIView):
    """POST /api/rummy/table/settle-win/: Settle a server-validated Rummy win.

    A declaration payload (``groups`` or flat ``hand`` plus ``wild_joker``) is
    required unless the round was already settled. Coins move only through
    ``RummySettlementService`` after the validator accepts the hand.
    """

    def post(self, request):
        req_user = _authenticated_user_or_none(request)
        if req_user is None:
            return Response({'success': False, 'message': 'Authentication credentials were not provided.'}, status=status.HTTP_401_UNAUTHORIZED)

        game_id = str(request.data.get('game_id') or '').strip()
        game, player = _active_table_player(req_user, game_id or None)
        if game is None or player is None:
            return Response({
                'success': False,
                'message': 'No active Rummy table found. Buy in before declaring.',
            }, status=status.HTTP_400_BAD_REQUEST)

        already_settled = game.is_settled
        if already_settled:
            if game.winner_id != req_user.id:
                return Response({
                    'success': False,
                    'message': 'No valid Rummy win found for this round. Declare a valid hand first.',
                }, status=status.HTTP_400_BAD_REQUEST)
        else:
            validation, error = _validate_declaration_payload(request, game)
            if error is not None:
                return Response(
                    {'success': False, 'code': 'INVALID_DECLARATION', 'message': error},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not validation['valid']:
                return Response({
                    'success': False,
                    'code': 'INVALID_DECLARATION',
                    'message': validation['reason'],
                    'data': {'ready': True, 'valid': False, 'score': validation.get('score', 0)},
                }, status=status.HTTP_400_BAD_REQUEST)
            _settle_declaration(game, req_user, validation)
            game.refresh_from_db()

        wallet = WalletService.get_or_create_wallet(req_user)
        return Response({
            'success': True,
            'data': {
                'game_id': str(game.id),
                'gross_payout': float(game.winning_amount),
                'net_payout': float(game.winning_amount),
                'wallet_balance': float(wallet.available_coins),
                'already_settled': already_settled,
            },
        }, status=status.HTTP_200_OK)


class RummyTableCheckDeclareView(RummyBaseAPIView):
    """POST /api/rummy/table/check-declare/: Non-mutating Rummy hand validation check."""

    def post(self, request):
        game_id = str(request.data.get('game_id') or '').strip()
        game, player = _active_table_player(request.user, game_id or None)
        if game is None or player is None:
            return Response(
                {'success': False, 'message': 'You are not seated at an active Rummy table.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        validation, error = _validate_declaration_payload(request, game)
        if error is not None:
            return Response(
                {
                    'success': True,
                    'data': {
                        'valid': False,
                        'reason': error,
                        'score': 0,
                        'groups': [],
                        'pure_sequences': 0,
                        'total_sequences': 0,
                        'sets': 0,
                    },
                },
                status=status.HTTP_200_OK,
            )

        classified = validation.get('groups', [])
        pure_count = sum(1 for g in classified if g.get('type') == 'PURE_SEQUENCE')
        seq_count = sum(1 for g in classified if g.get('type') in ('PURE_SEQUENCE', 'IMPURE_SEQUENCE'))
        set_count = sum(1 for g in classified if g.get('type') == 'SET')
        return Response(
            {
                'success': True,
                'data': {
                    'valid': bool(validation.get('valid')),
                    'reason': validation.get('reason', 'Valid 13-card Rummy declaration.'),
                    'score': validation.get('score', 0),
                    'groups': classified,
                    'pure_sequences': pure_count,
                    'total_sequences': seq_count,
                    'sets': set_count,
                },
            },
            status=status.HTTP_200_OK,
        )


class RummyTableActionView(RummyBaseAPIView):
    """POST /api/rummy/table/action/: Validate Rummy table gameplay actions.

    - A single human plays normally; bots fill the rest of the table client-side.
    - ``declare`` is only accepted when the submitted 13-card melds form a
      valid Rummy declaration; otherwise the player stays in the game and no
      coins move.
    """

    ALLOWED_ACTIONS = {
        'draw_closed',
        'draw_open',
        'discard',
        'declare',
        'bot_declare',
        'drop',
        'forfeit',
        'split',
    }

    def post(self, request):
        action = str(request.data.get('action') or '').strip().lower()
        game_id = str(request.data.get('game_id') or '').strip()
        round_id = str(request.data.get('round_id') or '').strip()
        card = request.data.get('card')

        if action not in self.ALLOWED_ACTIONS:
            return Response(
                {'success': False, 'message': f"Invalid action '{action}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        game, player = _active_table_player(request.user, game_id or None)
        if game is None or player is None:
            return Response(
                {'success': False, 'message': 'You are not seated at this Rummy table.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        if action == 'bot_declare':
            plan = RummyPatternService.get_round_plan(game)
            bot_key = str(request.data.get('bot') or plan.get('bot') or 'chirag').strip()
            if game.status == RummyGameSession.Status.COMPLETED or game.is_settled:
                if game.winner_id is None:
                    wallet = WalletService.get_or_create_wallet(request.user)
                    return Response({
                        'success': True,
                        'data': {
                            'game_id': str(game.id),
                            'round_id': round_id or str(game.id),
                            'action': 'bot_declare',
                            'winner': 'bot',
                            'bot': bot_key,
                            'settled': True,
                            'already_settled': True,
                            'scheduled_winner': plan.get('scheduled_winner'),
                            'match_plan': plan,
                            'wallet_balance': float(wallet.available_coins),
                        },
                    }, status=status.HTTP_200_OK)
                return Response(
                    {
                        'success': False,
                        'code': 'ROUND_ALREADY_SETTLED',
                        'message': 'This Rummy round has already been settled.',
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            player.status = RummyPlayerGame.Status.LOST
            player.save(update_fields=['status'])
            RummySettlementService.settle_game(game.id, None)
            game.refresh_from_db()
            payload = dict(game.result_payload or {})
            payload['bot_winner'] = bot_key
            game.result_payload = payload
            game.save(update_fields=['result_payload', 'updated_at'])

            wallet = WalletService.get_or_create_wallet(request.user)
            return Response({
                'success': True,
                'data': {
                    'game_id': str(game.id),
                    'round_id': round_id or str(game.id),
                    'action': 'bot_declare',
                    'winner': 'bot',
                    'bot': bot_key,
                    'settled': True,
                    'scheduled_winner': plan.get('scheduled_winner'),
                    'match_plan': plan,
                    'wallet_balance': float(wallet.available_coins),
                },
            }, status=status.HTTP_200_OK)

        if action in ('forfeit', 'drop'):
            # Dropping / forfeiting / invalid declaration ends the round with no
            # payout and closes the session so no single player stays dangling.
            if action == 'drop':
                player.status = RummyPlayerGame.Status.DROPPED
                player.save(update_fields=['status'])
            if not game.is_settled:
                RummySettlementService.settle_game(game.id, None)
                game.refresh_from_db()
            plan = RummyPatternService.get_round_plan(game)
            wallet = WalletService.get_or_create_wallet(request.user)
            return Response({
                'success': True,
                'data': {
                    'game_id': str(game.id),
                    'round_id': round_id or str(game.id),
                    'action': action,
                    'settled': True,
                    'scheduled_winner': plan.get('scheduled_winner'),
                    'match_plan': plan,
                    'wallet_balance': float(wallet.available_coins),
                },
            }, status=status.HTTP_200_OK)

        if action == 'declare':
            if game.status == RummyGameSession.Status.COMPLETED or game.is_settled:
                if game.winner_id == request.user.id:
                    wallet = WalletService.get_or_create_wallet(request.user)
                    return Response({
                        'success': True,
                        'data': {
                            'game_id': str(game.id),
                            'round_id': round_id or str(game.id),
                            'valid': True,
                            'already_settled': True,
                            'winning_amount': float(game.winning_amount),
                            'pot_amount': float(game.pot_amount),
                            'wallet_balance': float(wallet.available_coins),
                        },
                    }, status=status.HTTP_200_OK)
                return Response(
                    {
                        'success': False,
                        'code': 'ROUND_ALREADY_SETTLED',
                        'message': 'This Rummy round has already been settled.',
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            validation, error = _validate_declaration_payload(request, game)
            if error is not None:
                return Response(
                    {'success': False, 'code': 'INVALID_DECLARATION', 'message': error},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not validation['valid']:
                return Response({
                    'success': False,
                    'code': 'INVALID_DECLARATION',
                    'message': validation['reason'],
                    'data': {'ready': True, 'valid': False, 'score': validation.get('score', 0)},
                }, status=status.HTTP_400_BAD_REQUEST)

            result = _settle_declaration(game, request.user, validation)
            wallet = WalletService.get_or_create_wallet(request.user)
            return Response({
                'success': True,
                'data': {
                    'game_id': str(game.id),
                    'round_id': round_id or str(game.id),
                    'valid': True,
                    'winning_amount': result.get('winning_amount'),
                    'pot_amount': result.get('pot_amount'),
                    'groups': validation['groups'],
                    'wallet_balance': float(wallet.available_coins),
                },
            }, status=status.HTTP_200_OK)

        if action == 'split':
            if game.status == RummyGameSession.Status.COMPLETED or game.is_settled:
                return Response(
                    {'success': False, 'message': 'This Rummy round has already been settled.'},
                    status=status.HTTP_409_CONFLICT,
                )
            players = RummyGameRepository.get_players(game)
            if game.room.room_name != TABLE_ROOM_NAME or len(players) != 1:
                return Response(
                    {'success': False, 'message': 'Split settlement is only available on a 101 Pool solo-vs-bots table.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            effective_pot, commission, prize_pool = _effective_table_pot_and_prize(game, players)
            split_share = (prize_pool / Decimal('2')).quantize(Decimal('0.01'))
            result = RummySettlementService.settle_split(
                game.id,
                request.user,
                total_pot=effective_pot,
                commission=commission,
                payout_amount=split_share,
            )
            wallet = WalletService.get_or_create_wallet(request.user)
            return Response({
                'success': True,
                'data': {
                    'game_id': str(game.id),
                    'round_id': round_id or str(game.id),
                    'action': 'split',
                    'split': True,
                    'winning_amount': result.get('winning_amount'),
                    'pot_amount': result.get('pot_amount'),
                    'wallet_balance': float(wallet.available_coins),
                },
            }, status=status.HTTP_200_OK)

        wallet = WalletService.get_or_create_wallet(request.user)
        return Response({
            'success': True,
            'data': {
                'game_id': str(game.id),
                'round_id': round_id or str(game.id),
                'action': action,
                'card': card,
                'ready': True,
                'wallet_balance': float(wallet.available_coins),
            },
        }, status=status.HTTP_200_OK)
