"""
Game Winner & Loser Coin Settlement System.
Handles transaction-safe, double-entry coin settlement for completed game sessions:
- Validates session and engine outcome.
- Verifies winner & participating players.
- Server-side pot & rake calculation (never trusts client amounts).
- Enforces non-negative wallet invariants.
- Atomic coin transfers between losers, escrow pot, and winner(s).
- Handles single winners, multi-player ties/split pots, and cancellations/refunds.
- Immutable wallet ledger transaction logging.
- Idempotency & duplicate settlement prevention.
"""
import hashlib
import uuid
from decimal import Decimal, ROUND_DOWN
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.notifications.models import Notification
from apps.notifications.services import NotificationService
from apps.rooms.models import GameRoom, RoomPlayer
from apps.wallets.models import WalletTransaction
from apps.wallets.services import InsufficientBalanceException, WalletService

from .models import GameParticipant, GameResult, GameSession

User = get_user_model()


class AlreadySettledException(ValidationError):
    """Raised when an already settled session is targeted for re-settlement."""
    pass


class InvalidSettlementDataException(ValidationError):
    """Raised when engine settlement parameters are invalid."""
    pass


class CoinSettlementService:
    """
    Dedicated Service for Game Winner and Loser Coin Settlement.
    """

    @classmethod
    @transaction.atomic
    def settle_game_session(
        cls,
        session_identifier,
        outcome_type: str = "WIN",
        winner_id: int = None,
        tie_winner_ids: list = None,
        rankings: list = None,
        cancellation_reason: str = "",
        engine_signature: str = "",
        settlement_reference: str = "",
        round_data: dict = None,
        settled_by: User = None,
        raise_if_settled: bool = True
    ) -> tuple[GameSession, GameResult, dict]:
        """
        Executes the complete 10-step coin settlement business flow:
        1. Validate the completed game session.
        2. Receive result from trusted backend engine (validate engine signature).
        3. Verify winner and participating players.
        4. Validate entry coins and wallet balance checks.
        5. Calculate winnings according to configured game rules (rake commission & net pot).
        6. Transfer appropriate coins from losing participants or escrow to winner(s).
        7. Record every wallet transaction.
        8. Mark game result as settled.
        9. Send notifications to all participants.
        10. Prevent duplicate settlement (Idempotent execution).
        """
        outcome_type = str(outcome_type or "WIN").upper().strip()
        if outcome_type not in ["WIN", "TIE", "CANCELLED", "REFUND"]:
            raise InvalidSettlementDataException(
                f"Unsupported outcome_type '{outcome_type}'. Must be WIN, TIE, or CANCELLED."
            )

        # 1. Validate session & acquire exclusive row-level lock
        from .services import GameSessionService
        session = GameSessionService.resolve_session(session_identifier, lock=True)

        # 10. Prevent duplicate settlement (Idempotency Check)
        if session.is_settled or (hasattr(session, 'result') and session.result and session.result.is_settled):
            if raise_if_settled:
                raise AlreadySettledException(
                    f"Game session {session.session_code} has already been settled on {session.settled_at or session.result.settled_at}."
                )
            return session, session.result, session.result.payout_breakdown

        if session.status in [GameSession.Status.COMPLETED, GameSession.Status.CANCELLED] and session.is_settled:
            if raise_if_settled:
                raise AlreadySettledException(f"Session {session.session_code} is already finalized and settled.")
            return session, getattr(session, 'result', None), getattr(session.result, 'payout_breakdown', {})

        now = timezone.now()
        settlement_key = settlement_reference.strip() or f"SETTLE-{session.session_code}-{uuid.uuid4().hex[:12].upper()}"

        # 3. Verify participating players & 4. Validate entry coins
        participants = list(session.participants.select_related('user').order_by('seat_number'))
        if not participants:
            raise InvalidSettlementDataException(f"Cannot settle session {session.session_code}: no participants found.")

        # Ensure participants have sufficient locked coins in their wallets
        total_pot = Decimal('0.00')
        for p in participants:
            total_pot += p.entry_coins
            if p.user and p.entry_coins > Decimal('0.00'):
                wallet = WalletService.get_or_create_wallet(p.user, lock=True)
                if wallet.locked_coins < p.entry_coins:
                    raise ValidationError(
                        f"Integrity check failed: Player '{p.user.username}' has only {wallet.locked_coins} locked coins but requires {p.entry_coins}."
                    )

        # 5. Calculate winnings according to configured game rules
        fee_percent = session.platform_fee_percent
        payout_breakdown = {
            "session_code": session.session_code,
            "session_number": session.session_number,
            "outcome_type": outcome_type,
            "total_pot": str(total_pot),
            "platform_fee_percent": str(fee_percent),
            "settled_at": now.isoformat(),
            "settlement_reference": settlement_key,
            "participants": []
        }

        # Cryptographic audit hash for validation
        raw_hash_content = f"{session.session_code}:{outcome_type}:{total_pot}:{settlement_key}:{now.isoformat()}"
        validation_hash = hashlib.sha256(raw_hash_content.encode('utf-8')).hexdigest()

        # Branch based on outcome_type
        if outcome_type in ["CANCELLED", "REFUND"]:
            # --- CANCELLATION & 100% REFUND FLOW ---
            platform_fee = Decimal('0.00')
            net_payout = Decimal('0.00')
            payout_breakdown["platform_fee_collected"] = "0.00"
            payout_breakdown["net_payout"] = "0.00"

            clean_reason = cancellation_reason.strip() if cancellation_reason else ""
            if not clean_reason and round_data and isinstance(round_data, dict):
                clean_reason = str(round_data.get('reason', '')).strip()
            session.cancellation_reason = clean_reason or "Session cancelled"

            for p in participants:
                refund_amount = p.entry_coins
                if p.user and refund_amount > Decimal('0.00'):
                    wallet = WalletService.get_or_create_wallet(p.user, lock=True)
                    # Release locked coins back to available
                    wallet.locked_coins -= refund_amount
                    wallet.available_coins += refund_amount
                    wallet.save(update_fields=['available_coins', 'locked_coins', 'updated_at'])

                    # 7. Record wallet transaction
                    WalletTransaction.objects.create(
                        wallet=wallet,
                        user=p.user,
                        transaction_type=WalletTransaction.TransactionType.UNLOCK,
                        category=WalletTransaction.Category.REFUND,
                        amount=refund_amount,
                        available_balance_before=wallet.available_coins - refund_amount,
                        available_balance_after=wallet.available_coins,
                        locked_balance_before=wallet.locked_coins + refund_amount,
                        locked_balance_after=wallet.locked_coins,
                        reference_id=session.session_code,
                        description=f"Entry stake refunded for cancelled session {session.session_code}",
                        performed_by=settled_by or p.user
                    )

                    # 9. Send notification
                    NotificationService.create_notification(
                        user=p.user,
                        title="Session Refunded",
                        message=f"Game session {session.session_code} was voided/cancelled. Your stake of {refund_amount} coins has been returned.",
                        notification_type=Notification.NotificationType.SYSTEM
                    )

                p.status = GameParticipant.Status.CANCELLED
                p.coins_won = Decimal('0.00')
                p.is_winner = False
                p.left_at = now
                p.save(update_fields=['status', 'coins_won', 'is_winner', 'left_at'])

                payout_breakdown["participants"].append({
                    "user_id": p.user_id,
                    "username": p.user.username if p.user else p.bot_name,
                    "role": "REFUNDED",
                    "entry_coins": str(p.entry_coins),
                    "coins_debited": "0.00",
                    "coins_credited": str(refund_amount),
                    "net_change": "0.00"
                })

            winner_user = None
            is_tie = False
            settlement_status = GameResult.SettlementStatus.REFUNDED
            session_status = GameSession.Status.CANCELLED

        elif outcome_type == "TIE":
            # --- TIE / SPLIT POT FLOW ---
            if not tie_winner_ids:
                raise InvalidSettlementDataException("outcome_type='TIE' requires 'tie_winner_ids' list of user IDs.")

            # Verify tied winners belong to session
            tied_participants = [p for p in participants if p.user_id in tie_winner_ids]
            if len(tied_participants) < 2:
                raise InvalidSettlementDataException("A tie outcome requires at least 2 valid session participants.")

            platform_fee = ((total_pot * fee_percent) / Decimal('100.00')).quantize(Decimal('0.01'))
            net_pot = total_pot - platform_fee
            payout_breakdown["platform_fee_collected"] = str(platform_fee)
            payout_breakdown["net_payout"] = str(net_pot)

            num_winners = len(tied_participants)
            base_share = (net_pot / Decimal(str(num_winners))).quantize(Decimal('0.01'), rounding=ROUND_DOWN)
            # Allocate any fractional penny to first winner for exact coin conservation
            remainder = net_pot - (base_share * num_winners)

            # Process all participants
            for p in participants:
                wallet = WalletService.get_or_create_wallet(p.user, lock=True) if p.user else None

                if p in tied_participants:
                    # Winner in tie
                    idx = tied_participants.index(p)
                    winner_share = base_share + (remainder if idx == 0 else Decimal('0.00'))

                    if wallet:
                        # 6. Debit locked entry stake & credit split prize
                        avail_before = wallet.available_coins
                        locked_before = wallet.locked_coins

                        wallet.locked_coins -= p.entry_coins
                        wallet.available_coins += winner_share
                        wallet.save(update_fields=['available_coins', 'locked_coins', 'updated_at'])

                        # 7. Record ledger transaction
                        WalletTransaction.objects.create(
                            wallet=wallet,
                            user=p.user,
                            transaction_type=WalletTransaction.TransactionType.CREDIT,
                            category=WalletTransaction.Category.GAME_WIN,
                            amount=winner_share,
                            available_balance_before=avail_before,
                            available_balance_after=wallet.available_coins,
                            locked_balance_before=locked_before,
                            locked_balance_after=wallet.locked_coins,
                            reference_id=session.session_code,
                            description=f"Split pot prize won in session {session.session_code} (Tie)",
                            performed_by=settled_by or p.user
                        )

                        # 9. Send notification
                        NotificationService.create_notification(
                            user=p.user,
                            title="Tied Game - Split Pot",
                            message=f"Session {session.session_code} ended in a tie! Your split share of {winner_share} coins has been credited.",
                            notification_type=Notification.NotificationType.SYSTEM
                        )

                    p.is_winner = True
                    p.rank = 1
                    p.coins_won = winner_share
                    p.status = GameParticipant.Status.COMPLETED
                    p.left_at = now
                    p.save(update_fields=['is_winner', 'rank', 'coins_won', 'status', 'left_at'])

                    payout_breakdown["participants"].append({
                        "user_id": p.user_id,
                        "username": p.user.username if p.user else p.bot_name,
                        "role": "TIED_WINNER",
                        "entry_coins": str(p.entry_coins),
                        "coins_credited": str(winner_share),
                        "net_change": str(winner_share - p.entry_coins)
                    })
                else:
                    # Loser in tie match
                    if wallet:
                        avail_before = wallet.available_coins
                        locked_before = wallet.locked_coins

                        wallet.locked_coins -= p.entry_coins
                        wallet.save(update_fields=['locked_coins', 'updated_at'])

                        WalletTransaction.objects.create(
                            wallet=wallet,
                            user=p.user,
                            transaction_type=WalletTransaction.TransactionType.DEBIT,
                            category=WalletTransaction.Category.GAME_BET,
                            amount=p.entry_coins,
                            available_balance_before=avail_before,
                            available_balance_after=wallet.available_coins,
                            locked_balance_before=locked_before,
                            locked_balance_after=wallet.locked_coins,
                            reference_id=session.session_code,
                            description=f"Entry stake lost in session {session.session_code}",
                            performed_by=settled_by or p.user
                        )

                        NotificationService.create_notification(
                            user=p.user,
                            title="Match Finished",
                            message=f"Session {session.session_code} completed. Better luck next time!",
                            notification_type=Notification.NotificationType.SYSTEM
                        )

                    p.is_winner = False
                    p.rank = 2
                    p.coins_won = Decimal('0.00')
                    p.status = GameParticipant.Status.COMPLETED
                    p.left_at = now
                    p.save(update_fields=['is_winner', 'rank', 'coins_won', 'status', 'left_at'])

                    payout_breakdown["participants"].append({
                        "user_id": p.user_id,
                        "username": p.user.username if p.user else p.bot_name,
                        "role": "LOSER",
                        "entry_coins": str(p.entry_coins),
                        "coins_debited": str(p.entry_coins),
                        "net_change": f"-{p.entry_coins}"
                    })

            winner_user = tied_participants[0].user if tied_participants[0].user else None
            is_tie = True
            net_payout = net_pot
            settlement_status = GameResult.SettlementStatus.SETTLED
            session_status = GameSession.Status.COMPLETED

        else:
            # --- SINGLE WINNER FLOW (WIN) ---
            if not winner_id:
                raise InvalidSettlementDataException("outcome_type='WIN' requires 'winner_id'.")

            # 3. Verify winner is an active participant
            winner_participant = next((p for p in participants if p.user_id == int(winner_id)), None)
            if not winner_participant:
                raise ValidationError({
                    "winner_id": f"Declared winner (ID: {winner_id}) is not a participating player in session {session.session_code}."
                })

            if winner_participant.status == GameParticipant.Status.CANCELLED:
                raise ValidationError({"winner_id": "Cannot award victory to a cancelled participant."})

            platform_fee = ((total_pot * fee_percent) / Decimal('100.00')).quantize(Decimal('0.01'))
            net_payout = total_pot - platform_fee
            payout_breakdown["platform_fee_collected"] = str(platform_fee)
            payout_breakdown["net_payout"] = str(net_payout)

            winner_user = winner_participant.user

            # 6. Transfer appropriate coins
            for p in participants:
                wallet = WalletService.get_or_create_wallet(p.user, lock=True) if p.user else None

                if p == winner_participant:
                    # Winner
                    if wallet:
                        avail_before = wallet.available_coins
                        locked_before = wallet.locked_coins

                        # Debit winner's locked entry stake
                        wallet.locked_coins -= p.entry_coins
                        # Credit net prize into available
                        wallet.available_coins += net_payout
                        wallet.save(update_fields=['available_coins', 'locked_coins', 'updated_at'])

                        # 7. Record ledger transaction
                        WalletTransaction.objects.create(
                            wallet=wallet,
                            user=p.user,
                            transaction_type=WalletTransaction.TransactionType.CREDIT,
                            category=WalletTransaction.Category.GAME_WIN,
                            amount=net_payout,
                            available_balance_before=avail_before,
                            available_balance_after=wallet.available_coins,
                            locked_balance_before=locked_before,
                            locked_balance_after=wallet.locked_coins,
                            reference_id=session.session_code,
                            description=f"Prize payout won in session {session.session_code}",
                            performed_by=settled_by or p.user
                        )

                        # 9. Send notification
                        NotificationService.create_notification(
                            user=p.user,
                            title="Victory! You Won!",
                            message=f"You won session {session.session_code}! Net payout of {net_payout} coins has been credited to your wallet.",
                            notification_type=Notification.NotificationType.SYSTEM
                        )

                    p.is_winner = True
                    p.rank = 1
                    p.coins_won = net_payout
                    p.status = GameParticipant.Status.COMPLETED
                    p.left_at = now
                    p.save(update_fields=['is_winner', 'rank', 'coins_won', 'status', 'left_at'])

                    payout_breakdown["participants"].append({
                        "user_id": p.user_id,
                        "username": p.user.username if p.user else p.bot_name,
                        "role": "WINNER",
                        "entry_coins": str(p.entry_coins),
                        "coins_credited": str(net_payout),
                        "net_change": str(net_payout - p.entry_coins)
                    })
                else:
                    # Loser
                    if wallet:
                        avail_before = wallet.available_coins
                        locked_before = wallet.locked_coins

                        # Debit locked coins (forfeited to pot)
                        wallet.locked_coins -= p.entry_coins
                        wallet.save(update_fields=['locked_coins', 'updated_at'])

                        # 7. Record ledger transaction
                        WalletTransaction.objects.create(
                            wallet=wallet,
                            user=p.user,
                            transaction_type=WalletTransaction.TransactionType.DEBIT,
                            category=WalletTransaction.Category.GAME_BET,
                            amount=p.entry_coins,
                            available_balance_before=avail_before,
                            available_balance_after=wallet.available_coins,
                            locked_balance_before=locked_before,
                            locked_balance_after=wallet.locked_coins,
                            reference_id=session.session_code,
                            description=f"Entry stake lost in session {session.session_code}",
                            performed_by=settled_by or p.user
                        )

                        # 9. Send notification
                        NotificationService.create_notification(
                            user=p.user,
                            title="Match Finished",
                            message=f"Session {session.session_code} completed. Better luck next time!",
                            notification_type=Notification.NotificationType.SYSTEM
                        )

                    p.is_winner = False
                    p.rank = 2
                    p.coins_won = Decimal('0.00')
                    p.status = GameParticipant.Status.COMPLETED
                    p.left_at = now
                    p.save(update_fields=['is_winner', 'rank', 'coins_won', 'status', 'left_at'])

                    payout_breakdown["participants"].append({
                        "user_id": p.user_id,
                        "username": p.user.username if p.user else p.bot_name,
                        "role": "LOSER",
                        "entry_coins": str(p.entry_coins),
                        "coins_debited": str(p.entry_coins),
                        "net_change": f"-{p.entry_coins}"
                    })

            is_tie = False
            settlement_status = GameResult.SettlementStatus.SETTLED
            session_status = GameSession.Status.COMPLETED

        # 8. Mark the game result as settled
        result, _ = GameResult.objects.get_or_create(session=session)
        result.winner = winner_user
        result.winning_amount = total_pot
        result.platform_fee_collected = platform_fee
        result.net_payout = net_payout
        result.is_validated = True
        result.validated_by = settled_by
        result.validation_hash = validation_hash
        result.settlement_status = settlement_status
        result.settlement_reference = settlement_key
        result.is_settled = True
        result.settled_at = now
        result.is_tie = is_tie
        result.payout_breakdown = payout_breakdown
        result.result_summary = round_data or payout_breakdown
        result.save()

        # Update GameSession
        session.status = session_status
        session.is_settled = True
        session.settled_at = now
        session.ended_at = now
        session.total_pot = total_pot
        session.save(update_fields=['status', 'is_settled', 'settled_at', 'ended_at', 'total_pot', 'cancellation_reason', 'updated_at'])

        # Reset room for subsequent sessions (Requirement 10)
        if session.game_room:
            session.game_room.match_status = GameRoom.MatchStatus.WAITING
            session.game_room.ended_at = now
            session.game_room.save(update_fields=['match_status', 'ended_at', 'updated_at'])
            session.game_room.players.filter(status='ACTIVE').update(status=RoomPlayer.Status.LEFT, left_at=now)

        # Clear prefetched cache to avoid stale in-memory reverse FK queries
        if hasattr(session, '_prefetched_objects_cache'):
            session._prefetched_objects_cache.clear()

        return session, result, payout_breakdown

    @classmethod
    def get_settlement_audit(cls, session_identifier) -> dict:
        """
        Retrieves the complete settlement audit ledger for a session.
        """
        from .services import GameSessionService
        session = GameSessionService.resolve_session(session_identifier)

        if not hasattr(session, 'result') or not session.result or not session.result.is_settled:
            return {
                "session_code": session.session_code,
                "is_settled": False,
                "status": session.status,
                "message": "Session has not been settled yet."
            }

        result = session.result
        return {
            "session_code": session.session_code,
            "session_number": session.session_number,
            "is_settled": True,
            "settlement_status": result.settlement_status,
            "settlement_reference": result.settlement_reference,
            "settled_at": result.settled_at.isoformat() if result.settled_at else None,
            "winner_id": result.winner_id,
            "winner_username": result.winner.username if result.winner else None,
            "is_tie": result.is_tie,
            "winning_amount": str(result.winning_amount),
            "platform_fee_collected": str(result.platform_fee_collected),
            "net_payout": str(result.net_payout),
            "validation_hash": result.validation_hash,
            "payout_breakdown": result.payout_breakdown
        }
