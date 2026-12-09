"""
Dragon Tiger Settlement Service.
Handles outcome evaluation via the shared 10-round Bot/User pattern
(1 BOT, 2 USER, 3 USER, 4 BOT, 5 BOT, 6 BOT, 7 USER, 8 USER, 9 BOT, 10 BOT),
card dealing, payout calculations (1:1 Dragon/Tiger, 8:1 Tie), atomic wallet credit,
and automatic next round provisioning.
"""
from decimal import Decimal
from typing import Dict, Any, Optional
from django.db import transaction
from django.utils import timezone
from core.exceptions import ValidationException, EntityNotFoundException, PermissionDeniedException
from apps.wallet.services.wallet_service import WalletService
from apps.wallets.models import WalletTransaction
from apps.agents.commission_service import AgentCommissionService
from apps.games.services.result_control_service import GameResultControlService
from apps.games.models import LiveGameRound
from apps.games.dragon_tiger.repositories import (
    DragonTigerRoomRepository,
    DragonTigerRoundRepository,
    DragonTigerBetRepository,
)
from apps.games.dragon_tiger.constants import (
    DragonTigerSelection,
    DragonTigerRoundStatus,
    DragonTigerWinStatus,
    PAYOUT_MULTIPLIERS,
)
from .card_engine import CardEngine


class DragonTigerSettlementService:
    """Service handling game round resolution, payout calculations, and ledger updates."""

    @classmethod
    @transaction.atomic
    def settle_round(
        cls,
        room_id: int,
        round_id: int,
        user = None
    ) -> Dict[str, Any]:
        """
        Executes Deal and Settlement for a round:
        1. Validates round and locks room & round.
        2. Evaluates sequence outcome (WIN, LOSE, LOSE cycle).
        3. Deals matching cards for Dragon and Tiger.
        4. Calculates payouts according to payout ratios:
           - Dragon: 1:1 -> Payout = bet * 2
           - Tiger: 1:1  -> Payout = bet * 2
           - Tie: 8:1    -> Payout = bet * 9
        5. Atomically credits winners' wallets via WalletService.credit_coins.
        6. Updates bets and marks round as COMPLETED.
        7. Advances sequence cursor and automatically spawns next betting round.
        """
        room = DragonTigerRoomRepository.get_by_id(room_id, lock=True)
        if not room:
            raise EntityNotFoundException(message=f"Room with ID {room_id} not found.")

        round_obj = DragonTigerRoundRepository.get_by_id(round_id, lock=True)
        if not round_obj or round_obj.room_id != room.id:
            raise EntityNotFoundException(message=f"Round with ID {round_id} does not belong to room {room_id}.")

        # Fetch all bets on this round before any branch so both new and duplicate
        # settlements enforce the same caller authorization.
        bets = list(DragonTigerBetRepository.get_bets_for_round(round_obj, lock=True))
        cls._assert_caller_allowed(user, bets)

        if round_obj.status == DragonTigerRoundStatus.COMPLETED:
            # Idempotent response: reuse the existing next round; never spawn a new one here.
            next_active = DragonTigerRoundRepository.get_active_round_for_room(room)
            if not next_active or next_active.id == round_obj.id:
                next_active = DragonTigerRoundRepository.get_latest_round_for_room(
                    room, exclude_round_id=round_obj.id
                )
            user_bets = [b for b in bets if user and b.user_id == user.id]
            wallet_balance = 0.0
            if user:
                wallet = WalletService.get_or_create_wallet(user)
                wallet_balance = float(wallet.available_coins)
            return {
                "message": "Round was already settled",
                "round_id": round_obj.id,
                "round_number": round_obj.round_number,
                "result": round_obj.result,
                "dragon_card": round_obj.dragon_card,
                "tiger_card": round_obj.tiger_card,
                "sequence_outcome": round_obj.sequence_outcome,
                "user_bets": [
                    {
                        "bet_id": b.id,
                        "selection": b.selection,
                        "amount": float(b.amount),
                        "payout": float(b.payout),
                        "win_status": b.win_status
                    }
                    for b in user_bets
                ],
                "total_payout": float(sum(b.payout for b in user_bets)),
                "wallet_balance": wallet_balance,
                "next_round": cls._next_round_payload(next_active)
            }

        # Determine primary user's selection. Never fall back to another player's bet:
        # a caller may only settle a round in which they actually participate.
        user_bet = next((b for b in bets if user and b.user_id == user.id), None)
        user_selection = user_bet.selection if user_bet else DragonTigerSelection.DRAGON

        all_sides = [
            DragonTigerSelection.DRAGON,
            DragonTigerSelection.TIGER,
            DragonTigerSelection.TIE,
        ]
        losing_sides = [side for side in all_sides if side != user_selection]

        # Unified 10-round Bot/User cycle shared with the other games:
        # 1 BOT, 2 USER, 3 USER, 4 BOT, 5 BOT, 6 BOT, 7 USER, 8 USER, 9 BOT, 10 BOT.
        # A legitimate Admin live-round declaration still takes precedence.
        winning_selection, winner_role = GameResultControlService.resolve_round_outcome(
            game_type='DRAGON_TIGER',
            round_id=str(round_obj.id),
            user_selection=user_selection,
            all_sides=all_sides,
            losing_sides=losing_sides,
        )
        outcome_source = (
            'ADMIN' if winner_role == 'ADMIN' else f'PATTERN_{winner_role}'
        )
        user_won = (
            winner_role == 'USER'
            or (winner_role == 'ADMIN' and winning_selection == user_selection)
        )
        sequence_outcome = 'WIN' if user_won else 'LOSE'

        # Generate realistic cards reflecting this outcome
        dragon_card, tiger_card = CardEngine.deal_cards_for_result(winning_selection)

        # Settle each bet
        total_payout_for_requesting_user = Decimal('0.00')
        user_bets_summary = []

        for bet in bets:
            if bet.selection == winning_selection:
                multiplier = PAYOUT_MULTIPLIERS.get(bet.selection, Decimal('2.00'))
                gross_payout = bet.amount * multiplier

                # Deduct managing agent's commission from winning money & credit agent wallet
                dist = AgentCommissionService.distribute_win_with_commission(
                    user=bet.user,
                    gross_payout=gross_payout,
                    reference_id=f"DT-ROUND-{round_obj.id}",
                    description=f"Dragon Tiger Win on {bet.selection} (Round #{round_obj.round_number})",
                    category=WalletTransaction.Category.GAME_WIN,
                )
                net_payout = dist['net_user_payout']

                bet.win_status = DragonTigerWinStatus.WIN
                bet.payout = net_payout
                bet.save(update_fields=['win_status', 'payout', 'updated_at'])

                if user and bet.user_id == user.id:
                    total_payout_for_requesting_user += net_payout
            else:
                bet.win_status = DragonTigerWinStatus.LOSE
                bet.payout = Decimal('0.00')
                bet.save(update_fields=['win_status', 'payout', 'updated_at'])
                AgentCommissionService.credit_admin_loss(
                    user=bet.user,
                    loss_amount=bet.amount,
                    reference_id=f"DT-BET-{bet.id}",
                    description=f"Dragon Tiger Loss on {bet.selection} (Round #{round_obj.round_number})",
                )

            if user and bet.user_id == user.id:
                user_bets_summary.append({
                    "bet_id": bet.id,
                    "selection": bet.selection,
                    "amount": float(bet.amount),
                    "payout": float(bet.payout),
                    "win_status": bet.win_status
                })

        # Finalize round record
        DragonTigerRoundRepository.complete_round(
            round_obj=round_obj,
            result=winning_selection,
            dragon_card=dragon_card,
            tiger_card=tiger_card,
            sequence_outcome=sequence_outcome
        )

        # The 10-round Bot/User cycle is stored globally per game in
        # GamePatternCounter, so the room-level demo cursor is no longer advanced.

        # Auto-provision next active round so continuous flow is ready
        next_round = DragonTigerRoundRepository.get_or_create_active_round(room)

        # Fetch current user wallet balance if user present
        wallet_balance = 0.0
        if user:
            wallet = WalletService.get_or_create_wallet(user)
            wallet_balance = float(wallet.available_coins)

        transaction.on_commit(
            lambda r_id=room.id, rd_id=round_obj.id, nr_id=next_round.id: cls._broadcast_round_settled(r_id, rd_id, nr_id)
        )

        return {
            "message": "Round completed and settled",
            "round_id": round_obj.id,
            "round_number": round_obj.round_number,
            "result": winning_selection,
            "dragon_card": dragon_card,
            "tiger_card": tiger_card,
            "sequence_outcome": sequence_outcome,
            "outcome_source": outcome_source,
            "winner_role": winner_role,
            "user_bets": user_bets_summary,
            "total_payout": float(total_payout_for_requesting_user),
            "wallet_balance": wallet_balance,
            "next_round": cls._next_round_payload(next_round)
        }

    # ------------------------------------------------------------------
    # Shared LiveGameRound settlement
    # ------------------------------------------------------------------
    @classmethod
    def settle_current_round(
        cls,
        room_id: int,
        round_id: int,
        user=None,
    ) -> Dict[str, Any]:
        """Settle a Dragon Tiger round, using the shared cycle when applicable."""
        round_obj = DragonTigerRoundRepository.get_by_id(round_id)
        if not round_obj or round_obj.room_id != int(room_id):
            raise EntityNotFoundException(
                message=f"Round with ID {round_id} does not belong to room {room_id}."
            )
        if not round_obj.live_round_id:
            return cls.settle_round(room_id=room_id, round_id=round_id, user=user)

        lr = round_obj.live_round
        now = timezone.now()

        if lr.status == LiveGameRound.Status.CANCELLED:
            raise ValidationException(message="This round was cancelled.")

        if lr.status == LiveGameRound.Status.COMPLETED and lr.winning_side:
            already_settled = True
            resolved_side = lr.winning_side
        else:
            already_settled = False
            # If the manager already declared, its settlement has completed the
            # round; otherwise only auto-settle once the declaration window ends.
            if lr.winning_side:
                resolved_side = lr.winning_side
            elif now >= lr.declaration_deadline:
                totals, counts = {}, {}
                for bet in DragonTigerBetRepository.get_bets_for_round(round_obj):
                    side = (bet.selection or '').upper()
                    totals[side] = totals.get(side, Decimal('0.00')) + Decimal(str(bet.amount or 0))
                    counts[side] = counts.get(side, 0) + 1
                resolved_side = LiveGameRound.pick_least_total_side(
                    totals, counts, game_type='DRAGON_TIGER'
                )
                if not resolved_side:
                    from apps.games.services.live_round_service import LiveRoundService
                    LiveRoundService._cancel(lr, 'No bets placed during the betting window.')
                    raise ValidationException(message="No bets were placed in this round.")
            else:
                state = lr.get_timer_state(now=now)
                raise ValidationException(
                    message=(
                        "The round is still in its 15-second declaration window. "
                        f"Try again in {state['declaration_remaining_seconds']}s."
                    )
                )

        if not already_settled:
            cls.settle_live_round(lr, resolved_side, outcome_source='AUTO')

        round_obj.refresh_from_db()
        wallet_balance = 0.0
        user_bets_summary = []
        if user:
            from apps.games.dragon_tiger.models import DragonTigerBet, DragonTigerRound

            user_bets = list(
                DragonTigerBet.objects.filter(round=round_obj, user=user)
            )
            user_bets_summary = [
                {
                    "bet_id": b.id,
                    "selection": b.selection,
                    "amount": float(b.amount),
                    "payout": float(b.payout),
                    "win_status": b.win_status,
                }
                for b in user_bets
            ]
            wallet = WalletService.get_or_create_wallet(user)
            wallet_balance = float(wallet.available_coins)

        next_round = DragonTigerRoundRepository.get_or_create_active_round(round_obj.room)
        return {
            "message": "Round was already settled" if already_settled else "Round completed and settled",
            "round_id": round_obj.id,
            "round_number": round_obj.round_number,
            "live_round_id": lr.round_id,
            "result": round_obj.result,
            "dragon_card": round_obj.dragon_card,
            "tiger_card": round_obj.tiger_card,
            "sequence_outcome": round_obj.sequence_outcome,
            "outcome_source": lr.outcome_source,
            "winning_side": lr.winning_side,
            "user_bets": user_bets_summary,
            "total_payout": float(sum(b["payout"] for b in user_bets_summary)),
            "wallet_balance": wallet_balance,
            "next_round": cls._next_round_payload(next_round),
        }

    @classmethod
    @transaction.atomic
    def settle_live_round(
        cls,
        live_round: LiveGameRound,
        winning_side: str,
        outcome_source: str = 'AUTO',
        declared_by=None,
    ) -> Dict[str, Any]:
        """Settle every Dragon Tiger bet tied to one shared round."""
        lr = LiveGameRound.objects.select_for_update().filter(pk=live_round.pk).first()
        if not lr:
            raise EntityNotFoundException(message="Live round not found.")
        if lr.status == LiveGameRound.Status.COMPLETED:
            return {
                'round_id': lr.round_id,
                'winning_side': lr.winning_side,
                'already_settled': True,
            }
        if lr.status == LiveGameRound.Status.CANCELLED:
            raise ValidationException(message="This round has been cancelled.")

        winning_side = (winning_side or '').strip().upper()
        if winning_side not in (
            DragonTigerSelection.DRAGON,
            DragonTigerSelection.TIGER,
            DragonTigerSelection.TIE,
        ):
            raise ValidationException(message="Winning side must be DRAGON, TIGER or TIE.")

        from apps.games.dragon_tiger.models import DragonTigerBet, DragonTigerRound

        bets = list(
            DragonTigerBet.objects.select_for_update()
            .filter(round__live_round=lr)
            .select_related('user', 'round')
        )
        dt_rounds = list(
            DragonTigerRound.objects.select_for_update().filter(live_round=lr)
        )

        dragon_card, tiger_card = CardEngine.deal_cards_for_result(winning_side)
        now = timezone.now()

        for bet in bets:
            if bet.selection == winning_side:
                multiplier = PAYOUT_MULTIPLIERS.get(bet.selection, Decimal('2.00'))
                gross_payout = bet.amount * multiplier
                dist = AgentCommissionService.distribute_win_with_commission(
                    user=bet.user,
                    gross_payout=gross_payout,
                    reference_id=f"DT-ROUND-{lr.id}-{bet.id}",
                    description=f"Dragon Tiger Win on {bet.selection} (Round #{bet.round.round_number})",
                    category=WalletTransaction.Category.GAME_WIN,
                )
                bet.win_status = DragonTigerWinStatus.WIN
                bet.payout = dist['net_user_payout']
                bet.save(update_fields=['win_status', 'payout', 'updated_at'])
            else:
                bet.win_status = DragonTigerWinStatus.LOSE
                bet.payout = Decimal('0.00')
                bet.save(update_fields=['win_status', 'payout', 'updated_at'])
                AgentCommissionService.credit_admin_loss(
                    user=bet.user,
                    loss_amount=bet.amount,
                    reference_id=f"DT-BET-{bet.id}",
                    description=f"Dragon Tiger Loss on {bet.selection} (Round #{bet.round.round_number})",
                )

        for dt_round in dt_rounds:
            dt_round.result = winning_side
            dt_round.dragon_card = dragon_card
            dt_round.tiger_card = tiger_card
            dt_round.status = DragonTigerRoundStatus.COMPLETED
            dt_round.completed_at = now
            dt_round.declared_result = winning_side
            dt_round.declared_by = declared_by
            dt_round.declared_at = now
            dt_round.save(update_fields=[
                'result', 'dragon_card', 'tiger_card', 'status', 'completed_at',
                'declared_result', 'declared_by', 'declared_at', 'updated_at',
            ])

        lr.status = LiveGameRound.Status.COMPLETED
        lr.winning_side = winning_side
        lr.outcome_source = outcome_source
        lr.declared_by = declared_by
        lr.declared_at = now
        lr.settled_at = now
        lr.metadata = {
            **(lr.metadata or {}),
            'dragon_card': dragon_card,
            'tiger_card': tiger_card,
            'settled_bets': len(bets),
        }
        lr.save(update_fields=[
            'status', 'winning_side', 'outcome_source', 'declared_by',
            'declared_at', 'settled_at', 'metadata',
        ])

        return {
            'round_id': lr.round_id,
            'winning_side': winning_side,
            'outcome_source': outcome_source,
            'dragon_card': dragon_card,
            'tiger_card': tiger_card,
            'bets': len(bets),
        }

    @staticmethod
    def _broadcast_round_settled(room_id: int, round_id: int, next_round_id: int) -> None:
        from apps.games.dragon_tiger.services.dragon_tiger_sync_service import DragonTigerSyncService
        room = DragonTigerRoomRepository.get_by_id(room_id)
        round_obj = DragonTigerRoundRepository.get_by_id(round_id)
        next_round = DragonTigerRoundRepository.get_by_id(next_round_id)
        if room and round_obj:
            settled_snap = DragonTigerSyncService.build_round_snapshot(room, round_obj)
            DragonTigerSyncService.broadcast_event(room.id, 'game_result_declared', settled_snap)
            next_snap = DragonTigerSyncService.build_round_snapshot(room, next_round) if next_round else settled_snap
            DragonTigerSyncService.broadcast_event(
                room.id,
                'round_completed',
                {
                    'completed_round_id': round_obj.id,
                    'result': round_obj.result,
                    'dragon_card': round_obj.dragon_card,
                    'tiger_card': round_obj.tiger_card,
                    'next_round': next_snap,
                    **next_snap,
                },
            )

    @staticmethod
    def _is_admin(user) -> bool:
        if not user:
            return False
        return bool(
            getattr(user, 'is_staff', False)
            or getattr(user, 'is_superuser', False)
            or getattr(user, 'is_admin_role', False)
            or getattr(getattr(user, 'role', None), 'upper', lambda: '')() == 'ADMIN'
        )

    @classmethod
    def _assert_caller_allowed(cls, user, bets) -> None:
        """Only a bettor on this round (or an admin) may trigger its deal/settlement."""
        if cls._is_admin(user):
            return
        if not user:
            raise PermissionDeniedException(message="You must be signed in to settle this round.")
        if any(b.user_id == user.id for b in bets):
            return
        # A round with no bets has no payouts to protect; it can be dealt by any
        # authenticated user so an empty table can advance its demo sequence.
        if not bets:
            return
        raise PermissionDeniedException(message="You do not have a bet on this round.")

    @staticmethod
    def _next_round_payload(next_round) -> Optional[Dict[str, Any]]:
        if not next_round:
            return None
        return {
            "round_id": next_round.id,
            "round_number": next_round.round_number,
            "status": next_round.status,
            "remaining_time": next_round.remaining_time,
        }

