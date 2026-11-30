"""
Rummy Room Entry Service.
Validates room, bet limits, and user wallet; deducts bet atomically; creates/joins session.
"""
from decimal import Decimal
from django.db import transaction
from apps.games.rummy.constants import WS_EVENT_ROOM_JOINED, WS_EVENT_WALLET_UPDATED
from apps.games.rummy.exceptions import (
    InvalidBetError,
    InvalidGameStateError,
    RoomFullError,
)
from apps.games.rummy.models import RummyGameSession, RummyPlayerGame, RummyRoom
from apps.games.rummy.repositories import (
    RummyGameRepository,
    RummyRoomRepository,
    RummyWalletRepository,
)
from apps.games.rummy.services.ws_broadcast_service import RummyWebSocketService


class RummyRoomService:
    """Orchestrates joining a Rummy room and deducting the confirmed stake."""

    @staticmethod
    @transaction.atomic
    def join_room(user, room_id, bet_amount) -> dict:
        room = RummyRoomRepository.get_by_id(room_id, lock=True)

        if room.status == RummyRoom.Status.CLOSED:
            raise InvalidGameStateError("This Rummy room is currently closed.")

        bet = Decimal(str(bet_amount))
        from apps.games.services.game_config_guard import GameConfigGuard
        try:
            GameConfigGuard.validate_game_bet('rummy', bet)
        except Exception as exc:
            raise InvalidBetError(getattr(exc, 'message', str(exc)))
        if bet <= Decimal('0.00') or bet < room.min_bet or bet > room.max_bet:
            raise InvalidBetError(
                f"Bet amount must be between {room.min_bet} and {room.max_bet} coins."
            )

        session = RummyGameRepository.get_or_create_waiting_session(room)
        existing_players = RummyGameRepository.get_players(session, lock=True)

        # Prevent duplicate join & double-debit
        for p in existing_players:
            if p.user_id == user.id:
                raise InvalidGameStateError("You have already joined this Rummy room session.")

        if len(existing_players) >= room.max_players:
            raise RoomFullError(f"Room '{room.room_name}' is full (max {room.max_players} players).")

        # Deduct coins atomically from user wallet
        wallet, tx = RummyWalletRepository.deduct_bet(
            user=user,
            amount=bet,
            game_id=str(session.id),
            room_name=room.room_name,
        )

        seat_index = len(existing_players)
        player_game = RummyPlayerGame.objects.create(
            user=user,
            game=session,
            seat_index=seat_index,
            bet_amount=bet,
            status=RummyPlayerGame.Status.WAITING,
        )

        session.pot_amount += bet
        session.save(update_fields=['pot_amount', 'updated_at'])

        event_data = {
            'room_id': str(room.id),
            'room_name': room.room_name,
            'game_id': str(session.id),
            'user_id': user.id,
            'username': user.username,
            'seat_index': seat_index,
            'bet_amount': str(bet),
            'pot_amount': str(session.pot_amount),
            'players_count': seat_index + 1,
            'max_players': room.max_players,
        }

        RummyWebSocketService.broadcast_room(str(room.id), WS_EVENT_ROOM_JOINED, event_data)
        RummyWebSocketService.send_to_user(
            user.id,
            WS_EVENT_WALLET_UPDATED,
            {
                'user_id': user.id,
                'available_coins': str(wallet.available_coins),
                'locked_coins': str(wallet.locked_coins),
                'change': f"-{bet}",
                'reason': 'RUMMY_BET',
                'transaction_id': str(tx.id),
                'game_id': str(session.id),
            },
        )

        return {
            **event_data,
            'player_game_id': str(player_game.id),
            'wallet_balance': str(wallet.available_coins),
            'status': session.status,
        }

