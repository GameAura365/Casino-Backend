"""
Rummy Core Gameplay Service.
Handles start, draw-card, discard-card, declare, drop, auto-drop, timeout, status, and result.
"""
from typing import List, Optional
from django.db import transaction
from django.utils import timezone
from apps.games.rummy.constants import (
    FIRST_DROP_POINTS,
    MIDDLE_DROP_POINTS,
    WS_EVENT_CARD_DISCARDED,
    WS_EVENT_CARD_DISTRIBUTED,
    WS_EVENT_CARD_DRAWN,
    WS_EVENT_GAME_STARTED,
    WS_EVENT_PLAYER_DECLARED,
    WS_EVENT_TURN_CHANGED,
)
from apps.games.rummy.exceptions import (
    ForbiddenGameAccessError,
    InvalidCardActionError,
    InvalidDeclarationError,
    InvalidGameStateError,
    NotPlayerTurnError,
)
from apps.games.rummy.models import RummyGameSession, RummyPlayerGame, RummyRoom
from apps.games.rummy.repositories import RummyGameRepository
from apps.games.rummy.services.deck_service import RummyDeckService
from apps.games.rummy.services.pattern_service import RummyPatternService
from apps.games.rummy.services.redis_state_service import RummyRedisService
from apps.games.rummy.services.settlement_service import RummySettlementService
from apps.games.rummy.services.timer_service import RummyTimerService
from apps.games.rummy.services.validator_service import RummyValidatorService
from apps.games.rummy.services.ws_broadcast_service import RummyWebSocketService


class RummyGameService:
    """Enforces all Rummy gameplay rules, turn order, and state transitions."""

    @staticmethod
    def _next_active_player(players: List[RummyPlayerGame], current_user_id: int) -> Optional[RummyPlayerGame]:
        active = [p for p in players if p.status == RummyPlayerGame.Status.PLAYING]
        if not active:
            return None
        for idx, p in enumerate(active):
            if p.user_id == current_user_id:
                return active[(idx + 1) % len(active)]
        return active[0]

    @staticmethod
    def _sync_redis_state(game: RummyGameSession, players: List[RummyPlayerGame]) -> None:
        RummyRedisService.cache_game_state(
            str(game.id),
            {
                'game_id': str(game.id),
                'room_id': str(game.room_id),
                'status': game.status,
                'current_turn': game.current_turn_id,
                'pot_amount': str(game.pot_amount),
                'wild_joker': game.wild_joker,
                'open_top': game.open_pile[-1] if game.open_pile else None,
                'closed_count': len(game.deck_cards),
                'players': [
                    {
                        'user_id': p.user_id,
                        'username': p.user.username,
                        'seat_index': p.seat_index,
                        'status': p.status,
                        'score': p.score,
                        'cards_count': len(p.cards),
                    }
                    for p in players
                ],
            },
        )

    @classmethod
    @transaction.atomic
    def start_game(cls, user, game_id=None, room_id=None) -> dict:
        if game_id:
            game = RummyGameRepository.get_session(game_id, lock=True)
        elif room_id:
            latest = RummyGameRepository.get_latest_session_for_room(room_id)
            if not latest:
                raise InvalidGameStateError("No waiting Rummy session found for this room.")
            game = RummyGameRepository.get_session(latest.id, lock=True)
        else:
            latest = RummyGameRepository.get_latest_session_for_user(user)
            if not latest:
                raise InvalidGameStateError("You are not in an active or waiting Rummy session.")
            game = RummyGameRepository.get_session(latest.id, lock=True)

        if game.status != RummyGameSession.Status.WAITING:
            raise InvalidGameStateError(f"Cannot start game in '{game.status}' state.")

        players = RummyGameRepository.get_players(game, lock=True)
        if not any(p.user_id == user.id for p in players):
            raise NotPlayerTurnError("Only a player seated in the room can start the game.")

        required_players = max(2, int(game.room.min_players or 2))
        if len(players) < required_players:
            raise InvalidGameStateError(
                f"At least {required_players} players are required to start (currently {len(players)})."
            )

        hands, closed_deck, open_pile, wild_joker = RummyDeckService.deal_game(len(players))
        now = timezone.now()

        for idx, pg in enumerate(players):
            pg.cards = hands[idx]
            pg.status = RummyPlayerGame.Status.PLAYING
            pg.has_drawn = False
            pg.save(update_fields=['cards', 'status', 'has_drawn'])

        first_player = players[0]
        game.status = RummyGameSession.Status.ACTIVE
        game.deck_cards = closed_deck
        game.open_pile = open_pile
        game.wild_joker = wild_joker
        game.current_turn = first_player.user
        game.started_at = now
        game.turn_started_at = now
        game.save(update_fields=[
            'status', 'deck_cards', 'open_pile', 'wild_joker',
            'current_turn', 'started_at', 'turn_started_at', 'updated_at'
        ])

        room = RummyRoom.objects.select_for_update().get(id=game.room_id)
        room.status = RummyRoom.Status.IN_GAME
        room.save(update_fields=['status', 'updated_at'])

        cls._sync_redis_state(game, players)
        match_plan = RummyPatternService.assign_round_plan(
            game,
            user=user,
            bet_amount=game.pot_amount,
        )
        turn_seconds = game.room.turn_seconds
        RummyTimerService.start_turn_timer(str(game.id), first_player.user_id, turn_seconds)

        start_payload = {
            'game_id': str(game.id),
            'room_id': str(game.room_id),
            'status': game.status,
            'wild_joker': wild_joker,
            'open_top': open_pile[-1] if open_pile else None,
            'current_turn': first_player.user_id,
            'turn_seconds': turn_seconds,
            'pot_amount': str(game.pot_amount),
            'scheduled_winner': match_plan.get('scheduled_winner'),
            'match_plan': match_plan,
        }
        RummyWebSocketService.broadcast_room(str(game.room_id), WS_EVENT_GAME_STARTED, start_payload)
        RummyWebSocketService.broadcast_game(str(game.id), WS_EVENT_GAME_STARTED, start_payload)

        # Send private hand to each player individually
        for pg in players:
            RummyWebSocketService.send_to_user(
                pg.user_id,
                WS_EVENT_CARD_DISTRIBUTED,
                {
                    'game_id': str(game.id),
                    'cards': pg.cards,
                    'wild_joker': wild_joker,
                },
            )

        RummyWebSocketService.broadcast_game(
            str(game.id),
            WS_EVENT_TURN_CHANGED,
            {
                'game_id': str(game.id),
                'current_turn': first_player.user_id,
                'username': first_player.user.username,
                'turn_seconds': turn_seconds,
            },
        )

        return start_payload

    @classmethod
    @transaction.atomic
    def draw_card(cls, user, game_id, source: str = 'closed') -> dict:
        game = RummyGameRepository.get_session(game_id, lock=True)
        if game.status != RummyGameSession.Status.ACTIVE:
            raise InvalidGameStateError("Game is not active.")
        if game.current_turn_id != user.id:
            raise NotPlayerTurnError("It is not your turn to draw a card.")

        player = RummyGameRepository.get_player(game, user, lock=True)
        if not player or player.status != RummyPlayerGame.Status.PLAYING:
            raise InvalidGameStateError("You are not an active player in this game.")
        if player.has_drawn:
            raise InvalidCardActionError("You have already drawn a card this turn. Please discard or declare.")

        src = (source or 'closed').lower()
        if src == 'open':
            if not game.open_pile:
                raise InvalidCardActionError("Open pile is empty.")
            drawn_card = game.open_pile.pop()
        elif src == 'closed':
            if not game.deck_cards:
                if len(game.open_pile) <= 1:
                    raise InvalidCardActionError("No cards remaining in closed or open pile.")
                top_open = game.open_pile.pop()
                game.deck_cards = RummyDeckService.shuffle_deck(game.open_pile)
                game.open_pile = [top_open]
            drawn_card = game.deck_cards.pop()
        else:
            raise InvalidCardActionError("Invalid draw source. Must be 'closed' or 'open'.")

        player.cards = list(player.cards) + [drawn_card]
        player.has_drawn = True
        player.save(update_fields=['cards', 'has_drawn'])

        game.save(update_fields=['deck_cards', 'open_pile', 'updated_at'])
        cls._sync_redis_state(game, RummyGameRepository.get_players(game))

        RummyWebSocketService.broadcast_game(
            str(game.id),
            WS_EVENT_CARD_DRAWN,
            {
                'game_id': str(game.id),
                'user_id': user.id,
                'source': src,
                'open_top': game.open_pile[-1] if game.open_pile else None,
                'closed_count': len(game.deck_cards),
            },
        )

        return {
            'game_id': str(game.id),
            'drawn_card': drawn_card,
            'source': src,
            'cards': player.cards,
            'open_top': game.open_pile[-1] if game.open_pile else None,
            'closed_count': len(game.deck_cards),
        }

    @classmethod
    @transaction.atomic
    def discard_card(cls, user, game_id, card: str) -> dict:
        game = RummyGameRepository.get_session(game_id, lock=True)
        if game.status != RummyGameSession.Status.ACTIVE:
            raise InvalidGameStateError("Game is not active.")
        if game.current_turn_id != user.id:
            raise NotPlayerTurnError("It is not your turn to discard.")

        player = RummyGameRepository.get_player(game, user, lock=True)
        if not player or player.status != RummyPlayerGame.Status.PLAYING:
            raise InvalidGameStateError("You are not an active player in this game.")
        if not player.has_drawn:
            raise InvalidCardActionError("You must draw a card before discarding.")

        card_norm = card.strip().upper()
        cards = [c.strip().upper() for c in player.cards]
        if card_norm not in cards:
            raise InvalidCardActionError(f"Card '{card_norm}' is not in your hand.")

        cards.remove(card_norm)
        player.cards = cards
        player.has_drawn = False
        player.turns_taken += 1
        player.missed_turns = 0
        player.save(update_fields=['cards', 'has_drawn', 'turns_taken', 'missed_turns'])

        game.open_pile = list(game.open_pile) + [card_norm]
        players = RummyGameRepository.get_players(game)
        next_player = cls._next_active_player(players, user.id)

        game.current_turn = next_player.user if next_player else None
        game.turn_started_at = timezone.now()
        game.save(update_fields=['open_pile', 'current_turn', 'turn_started_at', 'updated_at'])

        cls._sync_redis_state(game, players)

        if next_player:
            RummyTimerService.start_turn_timer(str(game.id), next_player.user_id, game.room.turn_seconds)

        RummyWebSocketService.broadcast_game(
            str(game.id),
            WS_EVENT_CARD_DISCARDED,
            {
                'game_id': str(game.id),
                'user_id': user.id,
                'discarded_card': card_norm,
                'open_top': card_norm,
            },
        )
        if next_player:
            RummyWebSocketService.broadcast_game(
                str(game.id),
                WS_EVENT_TURN_CHANGED,
                {
                    'game_id': str(game.id),
                    'current_turn': next_player.user_id,
                    'username': next_player.user.username,
                    'turn_seconds': game.room.turn_seconds,
                },
            )

        return {
            'game_id': str(game.id),
            'discarded_card': card_norm,
            'cards': player.cards,
            'current_turn': next_player.user_id if next_player else None,
        }

    @classmethod
    @transaction.atomic
    def declare_game(cls, user, game_id, groups=None, discard_card: Optional[str] = None) -> dict:
        game = RummyGameRepository.get_session(game_id, lock=True)
        if game.status != RummyGameSession.Status.ACTIVE:
            raise InvalidGameStateError("Game is already completed or not active.")
        if game.current_turn_id != user.id:
            raise NotPlayerTurnError("You can only declare on your turn.")

        player = RummyGameRepository.get_player(game, user, lock=True)
        if not player or player.status != RummyPlayerGame.Status.PLAYING:
            raise InvalidGameStateError("You are not an active player in this game.")

        hand = [c.strip().upper() for c in player.cards]
        if player.has_drawn:
            if not discard_card:
                raise InvalidCardActionError("You drew a card; specify `discard_card` to declare with 13 cards.")
            disc_norm = discard_card.strip().upper()
            if disc_norm not in hand:
                raise InvalidCardActionError(f"Discard card '{disc_norm}' is not in your hand.")
            hand.remove(disc_norm)
            game.open_pile = list(game.open_pile) + [disc_norm]
            player.cards = hand
            player.has_drawn = False
            player.save(update_fields=['cards', 'has_drawn'])
            game.save(update_fields=['open_pile', 'updated_at'])

        validation = RummyValidatorService.validate_declaration(hand, game.wild_joker, groups=groups)
        if not validation['valid']:
            raise InvalidDeclarationError(
                validation['reason'],
                extra={'score': validation['score'], 'groups': validation['groups']},
            )

        # Valid declaration -> stop timers, compute opponent scores, settle immediately
        RummyTimerService.stop_timer(str(game.id))
        game.declared_at = timezone.now()
        game.save(update_fields=['declared_at', 'updated_at'])

        all_players = RummyGameRepository.get_players(game, lock=True)
        for p in all_players:
            if p.user_id != user.id and p.status == RummyPlayerGame.Status.PLAYING:
                p.score = RummyValidatorService.calculate_hand_points(p.cards, game.wild_joker)
                p.save(update_fields=['score'])

        RummyWebSocketService.broadcast_game(
            str(game.id),
            WS_EVENT_PLAYER_DECLARED,
            {
                'game_id': str(game.id),
                'user_id': user.id,
                'username': user.username,
                'groups': validation['groups'],
            },
        )

        return RummySettlementService.settle_game(game.id, user)

    @classmethod
    def check_declaration(cls, user, game_id, groups=None, discard_card: Optional[str] = None) -> dict:
        """Validate a 13-card declaration without mutating state or settling."""
        game = RummyGameRepository.get_session(game_id)
        if game.status != RummyGameSession.Status.ACTIVE:
            raise InvalidGameStateError("Game is not active.")
        player = RummyGameRepository.get_player(game, user)
        if not player or player.status != RummyPlayerGame.Status.PLAYING:
            raise InvalidGameStateError("You are not an active player in this game.")

        hand = [c.strip().upper() for c in player.cards]
        if player.has_drawn:
            if not discard_card:
                return {
                    'valid': False,
                    'reason': 'Select 1 card to discard (Finish Slot) before declaring with 13 cards.',
                    'score': RummyValidatorService.calculate_hand_points(hand, game.wild_joker),
                    'groups': [],
                    'card_count': len(hand),
                    'pure_sequences': 0,
                    'total_sequences': 0,
                    'sets': 0,
                    'wild_joker': game.wild_joker,
                }
            disc_norm = discard_card.strip().upper()
            if disc_norm not in hand:
                raise InvalidCardActionError(f"Discard card '{disc_norm}' is not in your hand.")
            hand.remove(disc_norm)

        validation = RummyValidatorService.validate_declaration(hand, game.wild_joker, groups=groups)
        classified = validation.get('groups', [])
        pure_count = sum(1 for g in classified if g.get('type') == 'PURE_SEQUENCE')
        seq_count = sum(1 for g in classified if g.get('type') in ('PURE_SEQUENCE', 'IMPURE_SEQUENCE'))
        set_count = sum(1 for g in classified if g.get('type') == 'SET')
        return {
            **validation,
            'card_count': len(hand),
            'pure_sequences': pure_count,
            'total_sequences': seq_count,
            'sets': set_count,
            'wild_joker': game.wild_joker,
        }

    @classmethod
    @transaction.atomic
    def drop_game(cls, user, game_id, auto: bool = False) -> dict:
        game = RummyGameRepository.get_session(game_id, lock=True)
        if game.status != RummyGameSession.Status.ACTIVE:
            raise InvalidGameStateError("Game is not active.")

        player = RummyGameRepository.get_player(game, user, lock=True)
        if not player or player.status != RummyPlayerGame.Status.PLAYING:
            raise InvalidGameStateError("You have already dropped or are not playing.")

        penalty = FIRST_DROP_POINTS if player.turns_taken == 0 else MIDDLE_DROP_POINTS
        player.status = RummyPlayerGame.Status.AUTO_DROPPED if auto else RummyPlayerGame.Status.DROPPED
        player.score = penalty
        player.dropped_at = timezone.now()
        player.has_drawn = False
        player.save(update_fields=['status', 'score', 'dropped_at', 'has_drawn'])

        remaining = RummyGameRepository.get_active_players(game)
        if len(remaining) == 1:
            result = RummySettlementService.settle_game(game.id, remaining[0].user)
            return {
                'game_id': str(game.id),
                'dropped_user_id': user.id,
                'status': player.status,
                'score': penalty,
                'game_completed': True,
                'result': result,
            }

        if game.current_turn_id == user.id:
            all_players = RummyGameRepository.get_players(game)
            next_player = cls._next_active_player(all_players, user.id)
            game.current_turn = next_player.user if next_player else None
            game.turn_started_at = timezone.now()
            game.save(update_fields=['current_turn', 'turn_started_at', 'updated_at'])
            if next_player:
                RummyTimerService.start_turn_timer(str(game.id), next_player.user_id, game.room.turn_seconds)
                RummyWebSocketService.broadcast_game(
                    str(game.id),
                    WS_EVENT_TURN_CHANGED,
                    {
                        'game_id': str(game.id),
                        'current_turn': next_player.user_id,
                        'username': next_player.user.username,
                        'turn_seconds': game.room.turn_seconds,
                    },
                )

        cls._sync_redis_state(game, RummyGameRepository.get_players(game))
        return {
            'game_id': str(game.id),
            'dropped_user_id': user.id,
            'status': player.status,
            'score': penalty,
            'game_completed': False,
        }

    @classmethod
    @transaction.atomic
    def handle_turn_timeout(cls, game_id: str, expected_user_id: int) -> None:
        """Auto-play (auto-discard if drawn, else auto-drop) when 30s turn timer hits 0."""
        game = RummyGameRepository.get_session(game_id, lock=True)
        if game.status != RummyGameSession.Status.ACTIVE or game.current_turn_id != expected_user_id:
            return

        player = RummyGameRepository.get_player(game, game.current_turn, lock=True)
        if not player or player.status != RummyPlayerGame.Status.PLAYING:
            return

        if player.has_drawn and player.cards:
            # Auto-discard last drawn card so turn advances cleanly
            last_card = player.cards[-1]
            cls.discard_card(player.user, game.id, last_card)
        else:
            cls.drop_game(player.user, game.id, auto=True)

    @staticmethod
    def get_status(user, game_id=None) -> dict:
        if game_id:
            game = RummyGameRepository.get_session(game_id)
        else:
            game = RummyGameRepository.get_latest_session_for_user(user)
            if not game:
                raise InvalidGameStateError("No Rummy game found for this user.")

        players = RummyGameRepository.get_players(game)
        my_player = next((p for p in players if p.user_id == user.id), None)
        remaining_seconds = (
            RummyRedisService.get_remaining_seconds(str(game.id))
            if game.status == RummyGameSession.Status.ACTIVE
            else 0
        )
        
        # Get scoreboard info
        from apps.games.rummy.models import RummyScoreboard, RummyPlayerScore
        scoreboard = RummyScoreboard.objects.filter(room=game.room).first()
        scoreboard_data = None
        if scoreboard:
            player_scores = RummyPlayerScore.objects.filter(scoreboard=scoreboard).select_related('user')
            scoreboard_data = {
                'game_count': scoreboard.game_count,
                'max_games': scoreboard.max_games,
                'round_limit': scoreboard.round_limit,
                'is_complete': scoreboard.is_complete(),
                'should_reset_next': scoreboard.should_reset_round(),
                'player_scores': [
                    {
                        'user_id': ps.user_id,
                        'username': ps.user.username,
                        'total_score': ps.total_score,
                        'games_played': ps.games_played,
                        'games_won': ps.games_won,
                        'is_bot': ps.is_bot,
                    }
                    for ps in player_scores
                ],
            }

        return {
            'game_id': str(game.id),
            'room_id': str(game.room_id),
            'room_name': game.room.room_name,
            'status': game.status,
            'pot_amount': str(game.pot_amount),
            'wild_joker': game.wild_joker,
            'open_top': game.open_pile[-1] if game.open_pile else None,
            'closed_count': len(game.deck_cards),
            'current_turn': game.current_turn_id,
            'current_turn_username': game.current_turn.username if game.current_turn else None,
            'remaining_seconds': remaining_seconds,
            'min_players': max(2, game.room.min_players),
            'max_players': game.room.max_players,
            'my_cards': my_player.cards if my_player else [],
            'my_has_drawn': my_player.has_drawn if my_player else False,
            'my_score': my_player.score if my_player else 0,
            'my_status': my_player.status if my_player else None,
            'scheduled_winner': RummyPatternService.get_round_plan(game).get('scheduled_winner'),
            'match_plan': RummyPatternService.get_round_plan(game),
            'result': game.result_payload if game.status == RummyGameSession.Status.COMPLETED else None,
            'players': [
                {
                    'user_id': p.user_id,
                    'username': p.user.username,
                    'seat_index': p.seat_index,
                    'status': p.status,
                    'score': p.score,
                    'cards_count': len(p.cards),
                    'is_winner': p.is_winner,
                }
                for p in players
            ],
            'scoreboard': scoreboard_data,
        }

    @staticmethod
    def get_result(game_id, user=None) -> dict:
        game = RummyGameRepository.get_session(game_id)
        if not user:
            raise ForbiddenGameAccessError("You are not allowed to view this game's result.")
        is_admin = bool(
            getattr(user, 'is_admin_role', False)
            or getattr(user, 'is_staff', False)
            or getattr(user, 'is_superuser', False)
        )
        if not is_admin and not RummyGameRepository.get_player(game, user):
            raise ForbiddenGameAccessError("You are not a player in this game.")
        if game.status != RummyGameSession.Status.COMPLETED:
            raise InvalidGameStateError("Game is not completed yet.")
        return game.result_payload

    @classmethod
    @transaction.atomic
    def start_next_game(cls, user, room_id) -> dict:
        """Start the next game in a room session if max_games not reached and not all bots lost."""
        from apps.games.rummy.models import RummyRoom, RummyScoreboard
        
        room = RummyRoom.objects.select_for_update().get(id=room_id)
        if room.status == RummyRoom.Status.CLOSED:
            raise InvalidGameStateError("This Rummy room is currently closed.")
        
        scoreboard, _ = RummyScoreboard.objects.select_for_update().get_or_create(
            room=room,
            defaults={'max_games': 10, 'round_limit': 5}
        )
        
        if scoreboard.is_complete():
            raise InvalidGameStateError(f"Maximum games ({scoreboard.max_games}) reached for this session.")
        
        # Check if all bots lost in previous game
        last_game = RummyGameRepository.get_latest_session_for_room(room_id)
        if last_game and last_game.status == RummyGameSession.Status.COMPLETED:
            result = last_game.result_payload
            if result and result.get('all_bots_lost'):
                raise InvalidGameStateError("All bots lost in previous game. Cannot continue with single human player.")
        
        # Create new waiting session only when at least 2 active players remain
        required_players = max(2, int(room.min_players or 2))
        rejoinable = []
        if last_game:
            prev_players = RummyGameRepository.get_players(last_game)
            rejoinable = [
                pg for pg in prev_players
                if pg.status not in (
                    RummyPlayerGame.Status.WAITING,
                    RummyPlayerGame.Status.DROPPED,
                    RummyPlayerGame.Status.AUTO_DROPPED,
                )
            ]
        if last_game and len(rejoinable) < required_players:
            raise InvalidGameStateError(
                f"Match ended: only {len(rejoinable)} active player(s) remain. "
                f"At least {required_players} players are required for the next round."
            )

        session = RummyGameSession.objects.create(room=room, status=RummyGameSession.Status.WAITING)

        for pg in rejoinable:
            RummyPlayerGame.objects.create(
                user=pg.user,
                game=session,
                seat_index=pg.seat_index,
                bet_amount=pg.bet_amount,
                status=RummyPlayerGame.Status.WAITING,
            )
            session.pot_amount += pg.bet_amount
        if rejoinable:
            session.save(update_fields=['pot_amount', 'updated_at'])
        
        return {
            'game_id': str(session.id),
            'room_id': str(room.id),
            'status': session.status,
            'game_number': scoreboard.game_count + 1,
            'pot_amount': str(session.pot_amount),
        }

