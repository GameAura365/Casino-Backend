"""
Dragon Tiger Bet Service.
Handles pre-bet validation, balance verification, and atomic bet confirmation.
"""
from decimal import Decimal
from typing import Dict, Any
from django.db import transaction
from core.exceptions import ValidationException, EntityNotFoundException, InsufficientBalanceException
from apps.wallet.services.wallet_service import WalletService
from apps.wallets.models import WalletTransaction
from apps.games.dragon_tiger.repositories import (
    DragonTigerRoomRepository,
    DragonTigerRoundRepository,
    DragonTigerBetRepository,
)
from apps.games.dragon_tiger.validators import validate_bet_selection, validate_bet_amount
from apps.games.dragon_tiger.constants import DragonTigerRoundStatus, DragonTigerRoomStatus


class DragonTigerBetService:
    """Business logic for bet placement and confirmation."""

    @classmethod
    def place_bet(
        cls,
        user,
        room_id: int,
        round_id: int,
        selection: str,
        bet_amount: Any
    ) -> Dict[str, Any]:
        """
        Step 5 & 6 in Dragon Tiger Flow:
        Validates:
        - User exists and has active wallet
        - Room exists and is active
        - Round exists and betting window is still open
        - Amount is within min_bet / max_bet
        - Wallet has sufficient available balance
        Returns confirmation prompt response.
        """
        clean_selection = validate_bet_selection(selection)

        room = DragonTigerRoomRepository.get_by_id(room_id)
        if not room or room.status != DragonTigerRoomStatus.ACTIVE:
            raise EntityNotFoundException(message="Active Dragon Tiger room not found.")

        amount = validate_bet_amount(bet_amount, min_bet=room.min_bet, max_bet=room.max_bet)
        from apps.games.services.game_config_guard import GameConfigGuard
        GameConfigGuard.validate_game_bet('dragon-tiger', amount)

        round_obj = DragonTigerRoundRepository.get_by_id(round_id)
        if not round_obj or round_obj.room_id != room.id:
            raise EntityNotFoundException(message="Specified round does not belong to this room.")

        if round_obj.status != DragonTigerRoundStatus.BETTING_OPEN:
            raise ValidationException(message="Betting window for this round is closed.")

        # Check wallet balance
        wallet = WalletService.get_or_create_wallet(user)
        if wallet.available_coins < amount:
            raise InsufficientBalanceException(
                message=f"Insufficient coins. Available: {wallet.available_coins}, Required: {amount}."
            )

        return {
            "message": "Confirm Bet",
            "room_id": room.id,
            "round_id": round_obj.id,
            "selection": clean_selection,
            "bet_amount": float(amount),
            "wallet_balance": float(wallet.available_coins),
        }

    @classmethod
    @transaction.atomic
    def confirm_bet(
        cls,
        user,
        room_id: int,
        round_id: int,
        selection: str,
        bet_amount: Any,
        client_request_id: str = ''
    ) -> Dict[str, Any]:
        """
        Step 7 in Dragon Tiger Flow:
        Atomically deducts bet amount from wallet under select_for_update.
        Creates DragonTigerBet record and WalletTransaction ledger entry.
        """
        clean_selection = validate_bet_selection(selection)

        room = DragonTigerRoomRepository.get_by_id(room_id, lock=True)
        if not room or room.status != DragonTigerRoomStatus.ACTIVE:
            raise EntityNotFoundException(message="Active Dragon Tiger room not found.")

        amount = validate_bet_amount(bet_amount, min_bet=room.min_bet, max_bet=room.max_bet)
        from apps.games.services.game_config_guard import GameConfigGuard
        GameConfigGuard.validate_game_bet('dragon-tiger', amount)

        round_obj = DragonTigerRoundRepository.get_by_id(round_id, lock=True)
        if not round_obj or round_obj.room_id != room.id:
            active_round = DragonTigerRoundRepository.get_active_round_for_room(room)
            if active_round:
                round_obj = active_round
            else:
                raise EntityNotFoundException(message="Specified round does not belong to this room.")

        if round_obj.status != DragonTigerRoundStatus.BETTING_OPEN:
            active_round = DragonTigerRoundRepository.get_active_round_for_room(room)
            if active_round and active_round.status == DragonTigerRoundStatus.BETTING_OPEN:
                round_obj = active_round
            else:
                raise ValidationException(message="Betting window for this round is closed.")

        # Idempotent duplicate-request guard
        clean_req_id = (client_request_id or '').strip()[:64]
        if clean_req_id:
            from apps.games.dragon_tiger.models import DragonTigerBet
            existing_bet = DragonTigerBet.objects.filter(
                user=user,
                round=round_obj,
                client_request_id=clean_req_id,
            ).first()
            if existing_bet:
                wallet = WalletService.get_or_create_wallet(user)
                return {
                    "message": "Bet confirmed successfully",
                    "bet_id": existing_bet.id,
                    "room_id": room.id,
                    "round_id": round_obj.id,
                    "selection": existing_bet.selection,
                    "bet_amount": float(existing_bet.amount),
                    "wallet_balance": float(wallet.available_coins),
                    "status": "confirmed",
                    "duplicate_prevented": True,
                }

        # Atomic wallet deduction with select_for_update
        wallet, tx = WalletService.debit_coins(
            user=user,
            amount=amount,
            category=WalletTransaction.Category.GAME_BET,
            reference_id=f"DT-ROUND-{round_obj.id}",
            description=f"Dragon Tiger Bet on {clean_selection} (Round #{round_obj.round_number})"
        )

        # Register 15-second Admin Result Override window
        from apps.games.services.result_control_service import GameResultControlService
        GameResultControlService.register_pending_round(
            game_type='DRAGON_TIGER',
            round_id=str(round_obj.id),
            user=user,
            user_selection=clean_selection,
            bet_amount=amount,
        )

        # Create Bet Record
        bet = DragonTigerBetRepository.create_bet(
            user=user,
            round_obj=round_obj,
            selection=clean_selection,
            amount=amount,
            client_request_id=clean_req_id or None,
        )

        from apps.games.dragon_tiger.services.dragon_tiger_sync_service import DragonTigerSyncService
        bet_totals = DragonTigerSyncService.get_bet_totals(round_obj)
        transaction.on_commit(
            lambda r_id=room.id, rd_id=round_obj.id, b_id=bet.id: cls._broadcast_committed_bet(r_id, rd_id, b_id)
        )

        return {
            "message": "Bet confirmed successfully",
            "bet_id": bet.id,
            "room_id": room.id,
            "round_id": round_obj.id,
            "selection": bet.selection,
            "bet_amount": float(bet.amount),
            "wallet_balance": float(wallet.available_coins),
            "status": "confirmed",
            "bet_totals": bet_totals,
        }

    @staticmethod
    def _broadcast_committed_bet(room_id: int, round_id: int, bet_id: int) -> None:
        from apps.games.dragon_tiger.models import DragonTigerBet
        from apps.games.dragon_tiger.services.dragon_tiger_sync_service import DragonTigerSyncService
        room = DragonTigerRoomRepository.get_by_id(room_id)
        round_obj = DragonTigerRoundRepository.get_by_id(round_id)
        bet = DragonTigerBet.objects.select_related('user').filter(id=bet_id).first()
        if room and round_obj and bet:
            DragonTigerSyncService.broadcast_bet_update(room, round_obj, bet)

