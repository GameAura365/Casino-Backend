"""
Dragon Tiger Settlement Service.
Handles outcome evaluation, demo sequence cycling (WIN -> LOSE -> LOSE),
card dealing, payout calculations (1:1 Dragon/Tiger, 8:1 Tie), atomic wallet credit,
and automatic next round provisioning.
"""
from decimal import Decimal
from typing import Dict, Any, Optional
from django.db import transaction
from core.exceptions import ValidationException, EntityNotFoundException
from apps.wallet.services.wallet_service import WalletService
from apps.wallets.models import WalletTransaction
from apps.agents.commission_service import AgentCommissionService
from apps.games.dragon_tiger.repositories import (
    DragonTigerRoomRepository,
    DragonTigerRoundRepository,
    DragonTigerBetRepository,
)
from apps.games.dragon_tiger.constants import (
    DragonTigerSelection,
    DragonTigerRoundStatus,
    DragonTigerWinStatus,
    RESULT_SEQUENCE,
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

        if round_obj.status == DragonTigerRoundStatus.COMPLETED:
            # Idempotent response: round was already settled, return settled outcome + active next round
            next_active = DragonTigerRoundRepository.get_or_create_active_round(room)
            user_bets = list(DragonTigerBetRepository.get_user_bets_for_round(user=user, round_obj=round_obj)) if user else []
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
                "next_round": {
                    "round_id": next_active.id,
                    "round_number": next_active.round_number,
                    "status": next_active.status,
                    "remaining_time": next_active.remaining_time
                }
            }

        # Fetch all bets on this round
        bets = list(DragonTigerBetRepository.get_bets_for_round(round_obj, lock=True))

        # Determine primary user's selection
        user_bet = None
        if user:
            user_bet = next((b for b in bets if b.user_id == user.id), None)
        if not user_bet and bets:
            user_bet = bets[0]

        # Resolve outcome: Admin override (if declared within 15s) else 10-round Bot/User pattern
        from apps.games.services.result_control_service import GameResultControlService
        winning_selection, target_outcome = GameResultControlService.resolve_round_outcome(
            game_type='DRAGON_TIGER',
            round_id=str(round_obj.id),
            user_selection=user_bet.selection if user_bet else '',
            all_sides=[DragonTigerSelection.DRAGON, DragonTigerSelection.TIGER, DragonTigerSelection.TIE],
            losing_sides=[DragonTigerSelection.DRAGON, DragonTigerSelection.TIGER],
        )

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
            sequence_outcome=target_outcome
        )

        # Advance room demo sequence cursor
        DragonTigerRoomRepository.advance_sequence_index(room, len(RESULT_SEQUENCE))

        # Auto-provision next active round so continuous flow is ready
        next_round = DragonTigerRoundRepository.get_or_create_active_round(room)

        # Fetch current user wallet balance if user present
        wallet_balance = 0.0
        if user:
            wallet = WalletService.get_or_create_wallet(user)
            wallet_balance = float(wallet.available_coins)

        return {
            "message": "Round completed and settled",
            "round_id": round_obj.id,
            "round_number": round_obj.round_number,
            "result": winning_selection,
            "dragon_card": dragon_card,
            "tiger_card": tiger_card,
            "sequence_outcome": target_outcome,
            "user_bets": user_bets_summary,
            "total_payout": float(total_payout_for_requesting_user),
            "wallet_balance": wallet_balance,
            "next_round": {
                "round_id": next_round.id,
                "round_number": next_round.round_number,
                "status": next_round.status,
                "remaining_time": next_round.remaining_time
            }
        }

    @classmethod
    def _determine_winning_side(cls, target_outcome: str, user_bet: Optional[Any]) -> str:
        """Calculates winning selection to enforce WIN or LOSE for primary bet."""
        if not user_bet:
            return DragonTigerSelection.DRAGON if target_outcome == "WIN" else DragonTigerSelection.TIGER

        user_sel = user_bet.selection
        if target_outcome == "WIN":
            return user_sel
        else:
            # LOSE: pick a different side than user's selection
            if user_sel == DragonTigerSelection.DRAGON:
                return DragonTigerSelection.TIGER
            elif user_sel == DragonTigerSelection.TIGER:
                return DragonTigerSelection.DRAGON
            else:
                return DragonTigerSelection.DRAGON

