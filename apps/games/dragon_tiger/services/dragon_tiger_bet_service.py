"""
Dragon Tiger Bet Service.
Handles pre-bet validation, balance verification, and atomic bet confirmation.
"""
from decimal import Decimal
from typing import Dict, Any
from django.db import transaction
from django.utils import timezone
from core.exceptions import ValidationException, EntityNotFoundException, InsufficientBalanceException
from apps.wallet.services.wallet_service import WalletService
from apps.wallets.models import WalletTransaction
from apps.games.services.live_round_service import LiveRoundService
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

        LiveRoundService.settle_if_due('DRAGON_TIGER')
        round_obj.refresh_from_db()
        if round_obj.status != DragonTigerRoundStatus.BETTING_OPEN:
            raise ValidationException(message="Betting window for this round is closed.")
        if round_obj.live_round_id and not round_obj.live_round.is_betting_open:
            raise ValidationException(
                message="Betting is closed for this round. Wait for the result, then press Deal Now to start the next round."
            )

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

        candidate_round = DragonTigerRoundRepository.get_by_id(round_id, lock=True)
        if candidate_round and candidate_round.room_id != room.id:
            candidate_round = None

        now = timezone.now()
        live_round = LiveRoundService.open_or_join('DRAGON_TIGER', now=now)
        if now >= live_round.betting_closes_at:
            raise ValidationException(
                message="Betting is closed for this round. Wait for the result, then press Deal Now to start the next round."
            )

        round_obj = DragonTigerRoundRepository.get_or_create_for_live_round(
            room=room,
            live_round=live_round,
            candidate_round=candidate_round,
        )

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
                state = live_round.get_timer_state(now=now)
                return {
                    "message": "Bet confirmed successfully",
                    "bet_id": existing_bet.id,
                    "room_id": room.id,
                    "round_id": round_obj.id,
                    "round_number": round_obj.round_number,
                    "live_round_id": live_round.round_id,
                    "selection": existing_bet.selection,
                    "bet_amount": float(existing_bet.amount),
                    "wallet_balance": float(wallet.available_coins),
                    "status": "confirmed",
                    "duplicate_prevented": True,
                    "countdown": state['declaration_remaining_seconds'],
                    "bettingCountdown": state['betting_remaining_seconds'],
                    "declarationCountdown": state['declaration_remaining_seconds'],
                    "roundCountdown": state['round_remaining_seconds'],
                    "bettingOpen": state['betting_open'],
                }

        # Atomic wallet deduction with select_for_update
        wallet, tx = WalletService.debit_coins(
            user=user,
            amount=amount,
            category=WalletTransaction.Category.GAME_BET,
            reference_id=f"DT-ROUND-{round_obj.id}",
            description=f"Dragon Tiger Bet on {clean_selection} (Round #{round_obj.round_number})"
        )

        # Register Admin Result Override window (legacy fallback compatibility)
        from apps.games.services.result_control_service import GameResultControlService
        GameResultControlService.register_pending_round(
            game_type='DRAGON_TIGER',
            round_id=str(round_obj.id),
            user=user,
            user_selection=clean_selection,
            bet_amount=amount,
            window_seconds=30,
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

        state = live_round.get_timer_state(now=now)
        return {
            "message": "Bet confirmed successfully",
            "bet_id": bet.id,
            "room_id": room.id,
            "round_id": round_obj.id,
            "round_number": round_obj.round_number,
            "live_round_id": live_round.round_id,
            "selection": bet.selection,
            "bet_amount": float(bet.amount),
            "wallet_balance": float(wallet.available_coins),
            "status": "confirmed",
            "bet_totals": bet_totals,
            "countdown": state['declaration_remaining_seconds'],
            "bettingCountdown": state['betting_remaining_seconds'],
            "declarationCountdown": state['declaration_remaining_seconds'],
            "roundCountdown": state['round_remaining_seconds'],
            "bettingOpen": state['betting_open'],
        }

    @classmethod
    @transaction.atomic
    def update_bet(
        cls,
        user,
        room_id: int,
        round_id: int,
        selection: str,
        bet_amount: Any,
    ) -> Dict[str, Any]:
        """Update or place a bet on the active round while its 20s betting window is open."""
        from apps.games.dragon_tiger.constants import DragonTigerWinStatus
        from apps.games.dragon_tiger.models import DragonTigerBet
        from apps.games.models import LiveGameRound

        clean_selection = validate_bet_selection(selection)

        room = DragonTigerRoomRepository.get_by_id(room_id, lock=True)
        if not room or room.status != DragonTigerRoomStatus.ACTIVE:
            raise EntityNotFoundException(message="Active Dragon Tiger room not found.")

        amount = validate_bet_amount(bet_amount, min_bet=room.min_bet, max_bet=room.max_bet)
        from apps.games.services.game_config_guard import GameConfigGuard
        GameConfigGuard.validate_game_bet('dragon-tiger', amount)

        round_obj = DragonTigerRoundRepository.get_by_id(round_id, lock=True)
        if not round_obj or round_obj.room_id != room.id:
            raise EntityNotFoundException(message="Specified round does not belong to this room.")

        now = timezone.now()
        lr = round_obj.live_round if round_obj.live_round_id else None
        if round_obj.status != DragonTigerRoundStatus.BETTING_OPEN:
            raise ValidationException(message="Betting window for this round has closed.")
        if lr and (lr.status != LiveGameRound.Status.BETTING_OPEN or now >= lr.betting_closes_at):
            raise ValidationException(message="Betting window for this round has closed; bets cannot be changed now.")

        existing_bets = list(
            DragonTigerBet.objects.select_for_update()
            .filter(
                user=user,
                round=round_obj,
                selection=clean_selection,
                win_status=DragonTigerWinStatus.PENDING,
            )
            .order_by('id')
        )
        old_total = sum((b.amount for b in existing_bets), Decimal('0.00'))
        diff = amount - old_total

        if diff > Decimal('0.00'):
            wallet, _tx = WalletService.debit_coins(
                user=user,
                amount=diff,
                category=WalletTransaction.Category.GAME_BET,
                reference_id=f"DT-ROUND-{round_obj.id}",
                description=f"Dragon Tiger Bet Updated +{diff} on {clean_selection} (Round #{round_obj.round_number})",
            )
        elif diff < Decimal('0.00'):
            wallet, _tx = WalletService.credit_coins(
                user=user,
                amount=-diff,
                category=WalletTransaction.Category.REFUND,
                reference_id=f"DT-ROUND-{round_obj.id}",
                description=f"Dragon Tiger Bet Adjusted {-diff} on {clean_selection} (Round #{round_obj.round_number})",
            )
        else:
            wallet = WalletService.get_or_create_wallet(user)

        if existing_bets:
            bet = existing_bets[0]
            bet.amount = amount
            bet.save(update_fields=['amount', 'updated_at'])
            for extra in existing_bets[1:]:
                extra.delete()
        else:
            bet = DragonTigerBetRepository.create_bet(
                user=user,
                round_obj=round_obj,
                selection=clean_selection,
                amount=amount,
            )

        from apps.games.dragon_tiger.services.dragon_tiger_sync_service import DragonTigerSyncService
        bet_totals = DragonTigerSyncService.get_bet_totals(round_obj)
        transaction.on_commit(
            lambda r_id=room.id, rd_id=round_obj.id, b_id=bet.id: cls._broadcast_committed_bet(r_id, rd_id, b_id)
        )

        state = lr.get_timer_state(now=now) if lr else round_obj.get_timer_state(now=now)
        return {
            "message": "Bet updated successfully",
            "bet_id": bet.id,
            "room_id": room.id,
            "round_id": round_obj.id,
            "round_number": round_obj.round_number,
            "live_round_id": lr.round_id if lr else None,
            "selection": bet.selection,
            "bet_amount": float(bet.amount),
            "wallet_balance": float(wallet.available_coins),
            "status": "updated",
            "bet_totals": bet_totals,
            "countdown": state['declaration_remaining_seconds'],
            "bettingCountdown": state['betting_remaining_seconds'],
            "declarationCountdown": state['declaration_remaining_seconds'],
            "roundCountdown": state.get('round_remaining_seconds', state['declaration_remaining_seconds']),
            "bettingOpen": state.get('betting_open', True),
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

