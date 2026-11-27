"""
Rummy Prize Pool Settlement Service.
Calculates prize pool, deducts platform commission, credits winner wallet atomically,
and prevents duplicate settlement via `is_settled` + row-level lock.
"""
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from apps.games.rummy.constants import WS_EVENT_GAME_COMPLETED, WS_EVENT_WALLET_UPDATED
from apps.games.rummy.models import RummyGameSession, RummyPlayerGame, RummyRoom
from apps.games.rummy.repositories import RummyWalletRepository
from apps.games.rummy.services.timer_service import RummyTimerService
from apps.games.rummy.services.ws_broadcast_service import RummyWebSocketService


class RummySettlementService:
    """Handles idempotent atomic settlement when a Rummy game concludes."""

    @classmethod
    @transaction.atomic
    def settle_game(cls, game_id, winner_user) -> dict:
        """
        Lock game session, compute commission & payout, credit winner,
        update all player statuses, and broadcast completion.
        """
        game = (
            RummyGameSession.objects
            .select_for_update()
            .select_related('room')
            .get(id=game_id)
        )

        # Idempotency guard: prevent duplicate result processing
        if game.is_settled:
            return game.result_payload

        RummyTimerService.stop_timer(str(game.id))

        now = timezone.now()
        total_pot = game.pot_amount
        commission_rate = game.room.commission_rate
        commission = (total_pot * commission_rate).quantize(Decimal('0.01'))
        winning_amount = (total_pot - commission).quantize(Decimal('0.01'))

        if winning_amount > Decimal('0.00') and winner_user is not None:
            wallet, _tx = RummyWalletRepository.credit_prize(
                user=winner_user,
                amount=winning_amount,
                game_id=str(game.id),
                description=f"Rummy win in {game.room.room_name} (Game {game.id})",
            )
            RummyWebSocketService.send_to_user(
                winner_user.id,
                WS_EVENT_WALLET_UPDATED,
                {
                    'user_id': winner_user.id,
                    'available_coins': str(wallet.available_coins),
                    'locked_coins': str(wallet.locked_coins),
                    'change': f"+{winning_amount}",
                    'reason': 'RUMMY_WIN',
                    'game_id': str(game.id),
                },
            )

        players = list(
            RummyPlayerGame.objects.select_for_update().select_related('user').filter(game=game)
        )
        winner_score = 0
        player_results = []
        for pg in players:
            if winner_user and pg.user_id == winner_user.id:
                pg.status = RummyPlayerGame.Status.WON
                pg.is_winner = True
                pg.score = 0
                winner_score = 0
            else:
                if pg.status == RummyPlayerGame.Status.PLAYING:
                    pg.status = RummyPlayerGame.Status.LOST
                pg.is_winner = False
            pg.save(update_fields=['status', 'is_winner', 'score'])
            player_results.append({
                'user_id': pg.user_id,
                'username': pg.user.username,
                'score': pg.score,
                'status': pg.status,
                'is_winner': pg.is_winner,
            })

        result_payload = {
            'winner_id': winner_user.id if winner_user else None,
            'winner_username': winner_user.username if winner_user else None,
            'winning_amount': str(winning_amount),
            'pot_amount': str(total_pot),
            'commission_amount': str(commission),
            'score': winner_score,
            'game_id': str(game.id),
            'declared_at': (game.declared_at or now).isoformat(),
            'players': player_results,
        }

        game.winner = winner_user
        game.status = RummyGameSession.Status.COMPLETED
        game.current_turn = None
        game.commission_amount = commission
        game.winning_amount = winning_amount
        game.declared_at = game.declared_at or now
        game.ended_at = now
        game.is_settled = True
        game.result_payload = result_payload
        game.save(update_fields=[
            'winner', 'status', 'current_turn', 'commission_amount',
            'winning_amount', 'declared_at', 'ended_at', 'is_settled', 'result_payload', 'updated_at'
        ])

        room = RummyRoom.objects.select_for_update().get(id=game.room_id)
        room.status = RummyRoom.Status.OPEN
        room.save(update_fields=['status', 'updated_at'])

        RummyWebSocketService.broadcast_game(str(game.id), WS_EVENT_GAME_COMPLETED, result_payload)
        RummyWebSocketService.broadcast_room(str(game.room_id), WS_EVENT_GAME_COMPLETED, result_payload)

        return result_payload

