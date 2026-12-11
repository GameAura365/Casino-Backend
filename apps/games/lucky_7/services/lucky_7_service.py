"""
Lucky 7 Service Layer.

Bets are grouped into a shared :class:`~apps.games.models.LiveGameRound`:
a 20 second betting window, a 25 second manager declaration window and a 30
second total cycle.  The winning side is the side with the **least total stake**
unless a manager declares a side before the deadline.
"""
import secrets
import uuid
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError, NotFound

from apps.wallets.models import Wallet, WalletTransaction
from apps.games.models import LiveGameRound
from apps.games.services.live_round_service import LiveRoundService
from ..constants import (
    Lucky7BetType,
    Lucky7WinStatus,
    PAYOUT_MULTIPLIERS,
    MIN_BET_AMOUNT,
    MAX_BET_AMOUNT,
    DEFAULT_COUNTDOWN_SECONDS,
)
from ..models import Lucky7Bet
from ..repositories import Lucky7Repository


class Lucky7Service:
    """Business logic for Lucky 7 Dice Game."""

    @staticmethod
    def _generate_bet_id() -> str:
        stamp = timezone.now().strftime('%m%d%H%M%S')
        rand_hex = uuid.uuid4().hex[:4].upper()
        return f"L7-{stamp}{rand_hex}"

    @staticmethod
    def _roll_two_dice():
        """Cryptographically secure random generation for 2 dice (1-6 each)."""
        d1 = secrets.randbelow(6) + 1
        d2 = secrets.randbelow(6) + 1
        total = d1 + d2
        if total < 7:
            result = Lucky7BetType.BELOW_7
        elif total == 7:
            result = Lucky7BetType.EXACT_7
        else:
            result = Lucky7BetType.ABOVE_7
        return d1, d2, total, result

    @classmethod
    def _dice_for_side(cls, target_side: str):
        """Deterministic dice that produce exactly ``target_side``."""
        side = (target_side or '').strip().upper()
        if side == Lucky7BetType.BELOW_7:
            return 1, 2, 3, Lucky7BetType.BELOW_7
        if side == Lucky7BetType.EXACT_7:
            return 3, 4, 7, Lucky7BetType.EXACT_7
        return 5, 6, 11, Lucky7BetType.ABOVE_7

    @classmethod
    def _roll_two_dice_for_side(cls, target_side: str):
        """Roll two dice until the sum matches ``target_side``."""
        side = (target_side or '').strip().upper()
        for _ in range(200):
            d1, d2, total, result = cls._roll_two_dice()
            if result == side:
                return d1, d2, total, result
        return cls._dice_for_side(side)

    @classmethod
    def _least_total_side(cls, live_round: LiveGameRound) -> str:
        totals, counts = {}, {}
        for bet in Lucky7Bet.objects.filter(live_round=live_round):
            side = (bet.bet_type or '').upper()
            totals[side] = totals.get(side, Decimal('0.00')) + Decimal(str(bet.bet_amount or 0))
            counts[side] = counts.get(side, 0) + 1
        return LiveGameRound.pick_least_total_side(totals, counts, game_type='LUCKY_7')

    @classmethod
    @transaction.atomic
    def place_bet(cls, user, bet_type: str, bet_amount: Decimal) -> dict:
        """
        Validates the bet, joins the open shared round, atomically debits the
        wallet and creates a PENDING Lucky7Bet record.
        """
        bet_type_clean = (bet_type or '').strip().upper()
        if bet_type_clean not in (Lucky7BetType.BELOW_7, Lucky7BetType.EXACT_7, Lucky7BetType.ABOVE_7):
            raise ValidationError({"bet_type": "Invalid bet type. Choose BELOW_7, EXACT_7, or ABOVE_7."})

        if bet_amount is None or bet_amount <= Decimal('0.00'):
            raise ValidationError({"bet_amount": "Bet amount must be greater than 0."})

        if bet_amount < MIN_BET_AMOUNT or bet_amount > MAX_BET_AMOUNT:
            raise ValidationError({
                "bet_amount": f"Bet amount must be between {MIN_BET_AMOUNT} and {MAX_BET_AMOUNT}."
            })

        from apps.games.services.game_config_guard import GameConfigGuard
        try:
            GameConfigGuard.validate_game_bet('lucky-7', bet_amount)
        except Exception as exc:
            raise ValidationError({"bet_amount": getattr(exc, 'message', str(exc))})

        now = timezone.now()
        live_round = LiveRoundService.open_or_join('LUCKY_7', now=now)
        if now >= live_round.betting_closes_at:
            raise ValidationError({
                "detail": "Betting is closed for this round. Press Deal Now to start the next round."
            })

        # Only one pending bet per player per spot in the same shared round.
        if Lucky7Bet.objects.filter(
            user=user,
            live_round=live_round,
            bet_type=bet_type_clean,
            win_status=Lucky7WinStatus.PENDING,
        ).exists():
            raise ValidationError({
                "detail": f"You already have a pending {bet_type_clean} bet in this round."
            })

        # Lock user wallet and validate balance
        wallet = Wallet.objects.select_for_update().filter(user=user).first()
        if not wallet:
            raise ValidationError({"wallet": "User wallet not found."})
        if wallet.is_locked:
            raise ValidationError({"wallet": "Your wallet is currently locked."})
        if wallet.available_coins < bet_amount:
            raise ValidationError({
                "bet_amount": f"Insufficient wallet balance. Available: {wallet.available_coins}, Required: {bet_amount}."
            })

        balance_before = wallet.available_coins
        wallet.available_coins -= bet_amount
        wallet.save(update_fields=['available_coins', 'updated_at'])

        bet_id = cls._generate_bet_id()
        bet = Lucky7Repository.create_bet(
            bet_id=bet_id,
            user=user,
            bet_type=bet_type_clean,
            bet_amount=bet_amount,
            win_status=Lucky7WinStatus.PENDING,
            live_round=live_round,
        )

        WalletTransaction.objects.create(
            wallet=wallet,
            user=user,
            transaction_type=WalletTransaction.TransactionType.DEBIT,
            category=WalletTransaction.Category.GAME_BET,
            amount=bet_amount,
            available_balance_before=balance_before,
            available_balance_after=wallet.available_coins,
            locked_balance_before=wallet.locked_coins,
            locked_balance_after=wallet.locked_coins,
            reference_id=bet_id,
            description=f"Lucky 7 Bet ({bet_type_clean}) - {bet_id}",
        )

        transaction.on_commit(lambda: LiveRoundService._notify_manager_live('LUCKY_7', event_type='bet_placed'))

        state = live_round.get_timer_state(now=now)
        return {
            "betId": bet.bet_id,
            "roundId": live_round.round_id,
            "betType": bet.bet_type,
            "betAmount": float(bet.bet_amount),
            "countdown": state['declaration_remaining_seconds'],
            "bettingCountdown": state['betting_remaining_seconds'],
            "declarationCountdown": state['declaration_remaining_seconds'],
            "roundCountdown": state['round_remaining_seconds'],
            "bettingOpen": state['betting_open'],
            "status": "STARTED",
            "walletBalance": float(wallet.available_coins),
        }

    @classmethod
    @transaction.atomic
    def update_bet(cls, user, bet_id: str, bet_type: str, bet_amount: Decimal) -> dict:
        """Update an existing pending Lucky 7 bet while the 20s betting window is open."""
        bet_type_clean = (bet_type or '').strip().upper()
        if bet_type_clean not in (Lucky7BetType.BELOW_7, Lucky7BetType.EXACT_7, Lucky7BetType.ABOVE_7):
            raise ValidationError({"bet_type": "Invalid bet type. Choose BELOW_7, EXACT_7, or ABOVE_7."})

        if bet_amount is None or bet_amount <= Decimal('0.00'):
            raise ValidationError({"bet_amount": "Bet amount must be greater than 0."})
        if bet_amount < MIN_BET_AMOUNT or bet_amount > MAX_BET_AMOUNT:
            raise ValidationError({
                "bet_amount": f"Bet amount must be between {MIN_BET_AMOUNT} and {MAX_BET_AMOUNT}."
            })

        from apps.games.services.game_config_guard import GameConfigGuard
        try:
            GameConfigGuard.validate_game_bet('lucky-7', bet_amount)
        except Exception as exc:
            raise ValidationError({"bet_amount": getattr(exc, 'message', str(exc))})

        bet = Lucky7Bet.objects.select_for_update().filter(bet_id=bet_id, user=user).first()
        if not bet:
            raise NotFound("Lucky 7 bet not found.")
        if bet.win_status != Lucky7WinStatus.PENDING:
            raise ValidationError({"detail": "This bet has already been settled."})

        now = timezone.now()
        live_round = bet.live_round
        if not live_round or live_round.status != LiveGameRound.Status.BETTING_OPEN or now >= live_round.betting_closes_at:
            raise ValidationError({"detail": "Betting window for this round has closed; bet can no longer be changed."})

        wallet = Wallet.objects.select_for_update().filter(user=user).first()
        if not wallet:
            raise ValidationError({"wallet": "User wallet not found."})
        if wallet.is_locked:
            raise ValidationError({"wallet": "Your wallet is currently locked."})

        diff = bet_amount - bet.bet_amount
        balance_before = wallet.available_coins
        if diff > Decimal('0.00'):
            if wallet.available_coins < diff:
                raise ValidationError({
                    "bet_amount": f"Insufficient wallet balance. Available: {wallet.available_coins}, Required: {diff}."
                })
            wallet.available_coins -= diff
            wallet.save(update_fields=['available_coins', 'updated_at'])
            WalletTransaction.objects.create(
                wallet=wallet,
                user=user,
                transaction_type=WalletTransaction.TransactionType.DEBIT,
                category=WalletTransaction.Category.GAME_BET,
                amount=diff,
                available_balance_before=balance_before,
                available_balance_after=wallet.available_coins,
                locked_balance_before=wallet.locked_coins,
                locked_balance_after=wallet.locked_coins,
                reference_id=bet.bet_id,
                description=f"Lucky 7 Bet Updated +{diff} ({bet_type_clean}) - {bet.bet_id}",
            )
        elif diff < Decimal('0.00'):
            refund = -diff
            wallet.available_coins += refund
            wallet.save(update_fields=['available_coins', 'updated_at'])
            WalletTransaction.objects.create(
                wallet=wallet,
                user=user,
                transaction_type=WalletTransaction.TransactionType.CREDIT,
                category=WalletTransaction.Category.REFUND,
                amount=refund,
                available_balance_before=balance_before,
                available_balance_after=wallet.available_coins,
                locked_balance_before=wallet.locked_coins,
                locked_balance_after=wallet.locked_coins,
                reference_id=bet.bet_id,
                description=f"Lucky 7 Bet Adjusted -{refund} ({bet_type_clean}) - {bet.bet_id}",
            )

        bet.bet_type = bet_type_clean
        bet.bet_amount = bet_amount
        bet.save(update_fields=['bet_type', 'bet_amount', 'updated_at'])

        transaction.on_commit(lambda: LiveRoundService._notify_manager_live('LUCKY_7'))

        state = live_round.get_timer_state(now=now)
        return {
            "betId": bet.bet_id,
            "roundId": live_round.round_id,
            "betType": bet.bet_type,
            "betAmount": float(bet.bet_amount),
            "countdown": state['declaration_remaining_seconds'],
            "bettingCountdown": state['betting_remaining_seconds'],
            "declarationCountdown": state['declaration_remaining_seconds'],
            "roundCountdown": state['round_remaining_seconds'],
            "bettingOpen": state['betting_open'],
            "status": "STARTED",
            "walletBalance": float(wallet.available_coins),
        }

    @classmethod
    @transaction.atomic
    def settle_live_round(
        cls,
        live_round: LiveGameRound,
        winning_side: str,
        outcome_source: str = 'AUTO',
        declared_by=None,
    ) -> dict:
        """Settle every pending Lucky 7 bet in a shared round with one outcome."""
        lr = LiveGameRound.objects.select_for_update().filter(pk=live_round.pk).first()
        if not lr:
            raise NotFound("Lucky 7 round not found.")
        if lr.status == LiveGameRound.Status.COMPLETED:
            return {
                "roundId": lr.round_id,
                "winningSide": lr.winning_side,
                "alreadySettled": True,
            }
        if lr.status == LiveGameRound.Status.CANCELLED:
            raise ValidationError({"detail": "This round has been cancelled."})

        winning_side = (winning_side or '').strip().upper()
        if winning_side not in (Lucky7BetType.BELOW_7, Lucky7BetType.EXACT_7, Lucky7BetType.ABOVE_7):
            raise ValidationError({"detail": "Winning side must be BELOW_7, EXACT_7 or ABOVE_7."})

        d1, d2, total, result = cls._dice_for_side(winning_side)

        bets = list(
            Lucky7Bet.objects.select_for_update()
            .filter(live_round=lr, win_status=Lucky7WinStatus.PENDING)
            .select_related('user')
        )

        results = []
        for bet in bets:
            is_win = (bet.bet_type == winning_side)
            multiplier = PAYOUT_MULTIPLIERS.get(bet.bet_type, Decimal('2.00'))
            gross_payout = (bet.bet_amount * multiplier) if is_win else Decimal('0.00')
            payout = Decimal('0.00')
            commission_amount = Decimal('0.00')
            win_status = Lucky7WinStatus.WIN if is_win else Lucky7WinStatus.LOSS

            if is_win and gross_payout > Decimal('0.00'):
                from apps.agents.commission_service import AgentCommissionService
                dist = AgentCommissionService.distribute_win_with_commission(
                    user=bet.user,
                    gross_payout=gross_payout,
                    reference_id=bet.bet_id,
                    description=f"Lucky 7 Win ({result}, Dice {d1}+{d2}={total}) - {bet.bet_id}",
                    category=WalletTransaction.Category.GAME_WIN,
                )
                payout = dist['net_user_payout']
                commission_amount = dist['commission_amount']
            elif not is_win and bet.bet_amount > Decimal('0.00'):
                from apps.agents.commission_service import AgentCommissionService
                AgentCommissionService.credit_admin_loss(
                    user=bet.user,
                    loss_amount=bet.bet_amount,
                    reference_id=bet.bet_id,
                    description=f"Lucky 7 Loss ({result}, Dice {d1}+{d2}={total}) - {bet.bet_id}",
                )

            bet.dice_1 = d1
            bet.dice_2 = d2
            bet.total = total
            bet.result = result
            bet.win_status = win_status
            bet.payout = payout
            bet.save(update_fields=[
                'dice_1', 'dice_2', 'total', 'result', 'win_status', 'payout', 'updated_at'
            ])

            results.append({
                'bet_id': bet.bet_id,
                'user_id': bet.user_id,
                'selection': bet.bet_type,
                'is_win': is_win,
                'payout': float(payout),
                'commission': float(commission_amount),
            })

        lr.status = LiveGameRound.Status.COMPLETED
        lr.winning_side = winning_side
        lr.outcome_source = outcome_source
        lr.declared_by = declared_by
        lr.declared_at = timezone.now()
        lr.settled_at = timezone.now()
        lr.metadata = {
            **(lr.metadata or {}),
            'dice': [d1, d2],
            'total': total,
            'settled_bets': len(results),
        }
        lr.save(update_fields=[
            'status', 'winning_side', 'outcome_source', 'declared_by',
            'declared_at', 'settled_at', 'metadata',
        ])

        return {
            "roundId": lr.round_id,
            "winningSide": winning_side,
            "outcomeSource": outcome_source,
            "dice": [d1, d2],
            "total": total,
            "bets": results,
        }

    @classmethod
    @transaction.atomic
    def declare_result(cls, user, bet_id: str) -> dict:
        """
        Returns the outcome for a bet. If the 25 second manager window has
        elapsed (and no manager declared), the shared round is auto-settled to
        the side with the least total stake.
        """
        bet = Lucky7Bet.objects.select_for_update().filter(bet_id=bet_id, user=user).first()
        if not bet:
            raise NotFound("Lucky 7 bet not found.")

        wallet = Wallet.objects.select_for_update().filter(user=user).first()

        def _settled_payload(obj):
            return {
                "betId": obj.bet_id,
                "roundId": obj.live_round.round_id if obj.live_round_id else None,
                "betType": obj.bet_type,
                "betAmount": float(obj.bet_amount),
                "dice1": obj.dice_1,
                "dice2": obj.dice_2,
                "total": obj.total,
                "result": obj.result,
                "status": obj.win_status,
                "payout": float(obj.payout),
                "walletBalance": float(wallet.available_coins) if wallet else 0.0,
            }

        # Idempotent return if already settled.
        if bet.win_status != Lucky7WinStatus.PENDING:
            return _settled_payload(bet)

        live_round = bet.live_round
        if not live_round:
            return cls._declare_legacy(bet, user)

        now = timezone.now()

        if live_round.status == LiveGameRound.Status.COMPLETED and live_round.winning_side:
            bet.refresh_from_db()
            return _settled_payload(bet)

        if not live_round.winning_side and now < live_round.declaration_deadline:
            state = live_round.get_timer_state(now=now)
            return {
                "betId": bet.bet_id,
                "roundId": live_round.round_id,
                "betType": bet.bet_type,
                "betAmount": float(bet.bet_amount),
                "dice1": None,
                "dice2": None,
                "total": None,
                "result": None,
                "status": "PENDING",
                "payout": 0.0,
                "winningSide": None,
                "remainingTime": state['declaration_remaining_seconds'],
                "declarationRemainingSeconds": state['declaration_remaining_seconds'],
                "walletBalance": float(wallet.available_coins) if wallet else 0.0,
            }

        winning_side = live_round.winning_side or cls._least_total_side(live_round)
        if not winning_side:
            LiveRoundService._cancel(live_round, 'No bets placed during the betting window.')
            raise ValidationError({"detail": "No bets were placed in this round."})

        cls.settle_live_round(live_round, winning_side, outcome_source='AUTO')
        bet.refresh_from_db()
        return _settled_payload(bet)

    @classmethod
    def _declare_legacy(cls, bet: Lucky7Bet, user) -> dict:
        """Settlement fallback for bets created before the shared round cycle."""
        from apps.games.services.result_control_service import GameResultControlService

        target_side, _ = GameResultControlService.resolve_round_outcome(
            game_type='LUCKY_7',
            round_id=bet.bet_id,
            user_selection=bet.bet_type,
            all_sides=[Lucky7BetType.BELOW_7, Lucky7BetType.EXACT_7, Lucky7BetType.ABOVE_7],
        )
        d1, d2, total, result = cls._dice_for_side(target_side)
        is_win = (bet.bet_type == result)
        multiplier = PAYOUT_MULTIPLIERS.get(bet.bet_type, Decimal('2.00'))
        gross_payout = (bet.bet_amount * multiplier) if is_win else Decimal('0.00')
        payout = Decimal('0.00')

        if is_win and gross_payout > Decimal('0.00'):
            from apps.agents.commission_service import AgentCommissionService
            dist = AgentCommissionService.distribute_win_with_commission(
                user=user,
                gross_payout=gross_payout,
                reference_id=bet.bet_id,
                description=f"Lucky 7 Win ({result}, Dice {d1}+{d2}={total}) - {bet.bet_id}",
                category=WalletTransaction.Category.GAME_WIN,
            )
            payout = dist['net_user_payout']
        elif not is_win and bet.bet_amount > Decimal('0.00'):
            from apps.agents.commission_service import AgentCommissionService
            AgentCommissionService.credit_admin_loss(
                user=user,
                loss_amount=bet.bet_amount,
                reference_id=bet.bet_id,
                description=f"Lucky 7 Loss ({result}, Dice {d1}+{d2}={total}) - {bet.bet_id}",
            )

        bet.dice_1 = d1
        bet.dice_2 = d2
        bet.total = total
        bet.result = result
        bet.win_status = Lucky7WinStatus.WIN if is_win else Lucky7WinStatus.LOSS
        bet.payout = payout
        bet.save(update_fields=[
            'dice_1', 'dice_2', 'total', 'result', 'win_status', 'payout', 'updated_at'
        ])

        wallet = Wallet.objects.filter(user=user).first()
        return {
            "betId": bet.bet_id,
            "betType": bet.bet_type,
            "betAmount": float(bet.bet_amount),
            "dice1": d1,
            "dice2": d2,
            "total": total,
            "result": result,
            "status": bet.win_status,
            "payout": float(payout),
            "walletBalance": float(wallet.available_coins) if wallet else 0.0,
        }

    @staticmethod
    def get_history(user, limit: int = 30) -> list:
        bets = Lucky7Repository.get_user_history(user, limit=limit)
        return [
            {
                "betId": b.bet_id,
                "betType": b.bet_type,
                "betAmount": float(b.bet_amount),
                "dice1": b.dice_1,
                "dice2": b.dice_2,
                "total": b.total,
                "result": b.result,
                "status": b.win_status,
                "payout": float(b.payout),
                "createdAt": b.created_at.isoformat() if b.created_at else None,
            }
            for b in bets
        ]
