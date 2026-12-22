"""
Rummy Prize Pool Settlement Service.
Calculates prize pool, deducts platform commission, credits winner wallet atomically,
and prevents duplicate settlement via `is_settled` + row-level lock.
"""
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from apps.games.rummy.constants import WS_EVENT_GAME_COMPLETED, WS_EVENT_WALLET_UPDATED
from apps.games.rummy.models import RummyGameSession, RummyPlayerGame, RummyRoom, RummyScoreboard, RummyPlayerScore
from apps.games.rummy.repositories import RummyWalletRepository
from apps.games.rummy.services.pattern_service import RummyPatternService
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

        pre_payload = dict(game.result_payload or {})
        existing_match_plan = pre_payload.get('match_plan')
        scheduled_winner = pre_payload.get('scheduled_winner')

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
        
        # Get or create scoreboard for this room
        scoreboard, _ = RummyScoreboard.objects.select_for_update().get_or_create(
            room=game.room,
            defaults={'max_games': 10, 'round_limit': 5}
        )
        
        # Check if we need to reset scores (after 5 rounds, 6th starts fresh)
        if scoreboard.should_reset_round():
            RummyPlayerScore.objects.filter(scoreboard=scoreboard).update(total_score=0, games_played=0, games_won=0, games_lost=0)
        
        # Increment game count
        scoreboard.game_count += 1
        scoreboard.save(update_fields=['game_count', 'updated_at'])
        
        winner_score = 0
        player_results = []
        for pg in players:
            # Get or create player score record
            player_score, _ = RummyPlayerScore.objects.select_for_update().get_or_create(
                scoreboard=scoreboard,
                user=pg.user,
                defaults={'is_bot': getattr(pg.user, 'is_bot', False)}
            )
            
            if winner_user and pg.user_id == winner_user.id:
                pg.status = RummyPlayerGame.Status.WON
                pg.is_winner = True
                pg.score = 0
                winner_score = 0
                player_score.games_won += 1
            else:
                if pg.status == RummyPlayerGame.Status.PLAYING:
                    pg.status = RummyPlayerGame.Status.LOST
                pg.is_winner = False
                player_score.games_lost += 1
                player_score.total_score += pg.score
            
            player_score.games_played += 1
            player_score.save(update_fields=['total_score', 'games_played', 'games_won', 'games_lost', 'updated_at'])
            
            pg.save(update_fields=['status', 'is_winner', 'score'])
            player_results.append({
                'user_id': pg.user_id,
                'username': pg.user.username,
                'score': pg.score,
                'status': pg.status,
                'is_winner': pg.is_winner,
                'total_score': player_score.total_score,
                'games_played': player_score.games_played,
                'games_won': player_score.games_won,
            })

        # Check if all non-winner players are bots (all bots lost). A forfeit
        # settles with no winner, so guard the winner lookups.
        winner_id = winner_user.id if winner_user else None
        human_players = [p for p in players if not getattr(p.user, 'is_bot', False) and p.user_id != winner_id]
        bot_players = [p for p in players if getattr(p.user, 'is_bot', False) and p.user_id != winner_id]
        all_bots_lost = len(bot_players) > 0 and len(human_players) == 0 and winner_user is not None and not getattr(winner_user, 'is_bot', False)
        
        # Check if session should continue (max games not reached and not all bots lost)
        session_should_continue = not scoreboard.is_complete() and not all_bots_lost

        result_payload = {
            'winner_id': winner_user.id if winner_user else None,
            'winner_username': winner_user.username if winner_user else None,
            'winning_amount': str(winning_amount),
            'pot_amount': str(total_pot),
            'commission_amount': str(commission),
            'score': winner_score,
            'game_id': str(game.id),
            'game_number': scoreboard.game_count,
            'declared_at': (game.declared_at or now).isoformat(),
            'players': player_results,
            'scoreboard': {
                'game_count': scoreboard.game_count,
                'max_games': scoreboard.max_games,
                'round_limit': scoreboard.round_limit,
                'is_complete': scoreboard.is_complete(),
                'should_reset_next': scoreboard.should_reset_round(),
            },
            'all_bots_lost': all_bots_lost,
            'session_should_continue': session_should_continue,
            'scheduled_winner': scheduled_winner,
            'match_plan': existing_match_plan,
        }

        winner_role = (
            'USER'
            if winner_user is not None and not getattr(winner_user, 'is_bot', False)
            else 'BOT'
        )
        RummyPatternService.mark_settled(game, winner_role)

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

    @classmethod
    @transaction.atomic
    def settle_split(
        cls,
        game_id,
        participant_user,
        *,
        total_pot: Decimal,
        commission: Decimal,
        payout_amount: Decimal,
    ) -> dict:
        """
        Settle a 101-Pool 2-survivor split atomically: credit the human
        participant's split share, lock ``is_settled``, and record completion.
        """
        game = (
            RummyGameSession.objects
            .select_for_update()
            .select_related('room')
            .get(id=game_id)
        )

        if game.is_settled:
            return game.result_payload

        RummyTimerService.stop_timer(str(game.id))

        pre_payload = dict(game.result_payload or {})
        existing_match_plan = pre_payload.get('match_plan')
        scheduled_winner = pre_payload.get('scheduled_winner')

        now = timezone.now()
        payout = Decimal(str(payout_amount)).quantize(Decimal('0.01'))
        pot = Decimal(str(total_pot)).quantize(Decimal('0.01'))
        comm = Decimal(str(commission)).quantize(Decimal('0.01'))

        if payout > Decimal('0.00') and participant_user is not None:
            wallet, _tx = RummyWalletRepository.credit_prize(
                user=participant_user,
                amount=payout,
                game_id=str(game.id),
                description=f"Rummy 101 Pool split share in {game.room.room_name} (Game {game.id})",
            )
            RummyWebSocketService.send_to_user(
                participant_user.id,
                WS_EVENT_WALLET_UPDATED,
                {
                    'user_id': participant_user.id,
                    'available_coins': str(wallet.available_coins),
                    'locked_coins': str(wallet.locked_coins),
                    'change': f"+{payout}",
                    'reason': 'RUMMY_SPLIT_WIN',
                    'game_id': str(game.id),
                },
            )

        RummyPlayerGame.objects.filter(game=game, user=participant_user).update(
            status=RummyPlayerGame.Status.WON,
            is_winner=True,
        )

        result_payload = {
            'winner_id': participant_user.id if participant_user else None,
            'winner_username': participant_user.username if participant_user else None,
            'winning_amount': str(payout),
            'pot_amount': str(pot),
            'commission_amount': str(comm),
            'split': True,
            'game_id': str(game.id),
            'declared_at': now.isoformat(),
            'scheduled_winner': scheduled_winner,
            'match_plan': existing_match_plan,
        }

        RummyPatternService.mark_settled(game, 'USER')

        game.pot_amount = pot
        game.winner = participant_user
        game.status = RummyGameSession.Status.COMPLETED
        game.current_turn = None
        game.commission_amount = comm
        game.winning_amount = payout
        game.declared_at = game.declared_at or now
        game.ended_at = now
        game.is_settled = True
        game.result_payload = result_payload
        game.save(update_fields=[
            'pot_amount', 'winner', 'status', 'current_turn', 'commission_amount',
            'winning_amount', 'declared_at', 'ended_at', 'is_settled', 'result_payload', 'updated_at'
        ])

        room = RummyRoom.objects.select_for_update().get(id=game.room_id)
        room.status = RummyRoom.Status.OPEN
        room.save(update_fields=['status', 'updated_at'])

        RummyWebSocketService.broadcast_game(str(game.id), WS_EVENT_GAME_COMPLETED, result_payload)
        RummyWebSocketService.broadcast_room(str(game.room_id), WS_EVENT_GAME_COMPLETED, result_payload)

        return result_payload


