"""
ACID-Compliant Wallet Locking & Settlement Service for Teen Patti.
Uses transaction.atomic() and select_for_update() with deterministic lock ordering.
"""
from decimal import Decimal
from typing import List
from django.db import transaction

from core.exceptions import InsufficientBalanceException, WalletFrozenException, ValidationException
from apps.wallets.models import Wallet, WalletTransaction
from apps.agents.commission_service import AgentCommissionService


class TeenPattiWalletService:
    """Handles Teen Patti fund locking, unlocking, permanent loss deduction, and winner payout."""

    @classmethod
    @transaction.atomic
    def lock_bet_funds(
        cls,
        user,
        amount: Decimal,
        reference_id: str,
        description: str,
    ) -> Wallet:
        """
        Deducts amount from available_coins and increases locked_coins atomically.
        Example: Available 1000, Locked 0 -> Bet 100 -> Available 900, Locked 100.
        """
        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            raise ValidationException(message="Bet amount must be greater than 0.")

        wallet, _ = Wallet.objects.get_or_create(user=user)
        wallet = Wallet.objects.select_for_update().get(pk=wallet.pk)

        if wallet.is_locked:
            raise WalletFrozenException(message="Your wallet is currently frozen.")
        if wallet.available_coins < amount:
            raise InsufficientBalanceException(
                message=f"Insufficient balance. Available: {wallet.available_coins}, Required: {amount}."
            )

        avail_before = wallet.available_coins
        locked_before = wallet.locked_coins

        wallet.available_coins -= amount
        wallet.locked_coins += amount
        wallet.save(update_fields=['available_coins', 'locked_coins', 'updated_at'])

        WalletTransaction.objects.create(
            wallet=wallet,
            user=user,
            transaction_type=WalletTransaction.TransactionType.LOCK,
            category=WalletTransaction.Category.GAME_BET,
            amount=amount,
            available_balance_before=avail_before,
            available_balance_after=wallet.available_coins,
            locked_balance_before=locked_before,
            locked_balance_after=wallet.locked_coins,
            reference_id=reference_id,
            description=description[:255],
            performed_by=user,
        )
        return wallet

    @classmethod
    @transaction.atomic
    def settle_round_wallets(
        cls,
        winner_player,
        all_players: List,
        pot_amount: Decimal,
        reference_id: str,
        description: str,
    ) -> dict:
        """
        Atomically settles all players' locked funds at the end of a Teen Patti round:
        - Clears locked_coins for all participants.
        - Credits pot_amount to winner (deducting managing agent commission if configured).
        """
        pot_amount = Decimal(str(pot_amount))
        user_ids = sorted({p.user_id for p in all_players})
        for uid in user_ids:
            Wallet.objects.get_or_create(user_id=uid)

        wallets_by_uid = {
            w.user_id: w
            for w in Wallet.objects.select_for_update().filter(user_id__in=user_ids).order_by('user_id')
        }

        # 1. Clear locked_coins for every player (unlock winner's stake, deduct losers' locked stake)
        for p in all_players:
            locked_amt = Decimal(str(p.locked_amount or 0))
            if locked_amt <= Decimal('0.00'):
                continue
            w = wallets_by_uid[p.user_id]
            locked_before = w.locked_coins
            deduct = min(locked_before, locked_amt)
            w.locked_coins = locked_before - deduct
            w.save(update_fields=['locked_coins', 'updated_at'])

            is_winner = (p.user_id == winner_player.user_id)
            WalletTransaction.objects.create(
                wallet=w,
                user=p.user,
                transaction_type=WalletTransaction.TransactionType.UNLOCK if is_winner else WalletTransaction.TransactionType.DEBIT,
                category=WalletTransaction.Category.GAME_BET,
                amount=deduct,
                available_balance_before=w.available_coins,
                available_balance_after=w.available_coins,
                locked_balance_before=locked_before,
                locked_balance_after=w.locked_coins,
                reference_id=reference_id,
                description=f"Teen Patti {'Stake Unlocked' if is_winner else 'Loss Settled'} ({reference_id})"[:255],
                performed_by=p.user,
            )

        # 2. Credit Pot to winner (with managing agent commission cut if configured)
        dist = AgentCommissionService.distribute_win_with_commission(
            user=winner_player.user,
            gross_payout=pot_amount,
            reference_id=reference_id,
            description=description,
            category=WalletTransaction.Category.GAME_WIN,
        )
        return dist

    @classmethod
    @transaction.atomic
    def refund_locked_funds(cls, user, amount: Decimal, reference_id: str, description: str) -> Wallet:
        """Unlocks locked_coins back to available_coins on round cancellation."""
        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            wallet, _ = Wallet.objects.get_or_create(user=user)
            return wallet

        wallet = Wallet.objects.select_for_update().get(user=user)
        refund_amt = min(wallet.locked_coins, amount)
        if refund_amt <= Decimal('0.00'):
            return wallet

        avail_before = wallet.available_coins
        locked_before = wallet.locked_coins
        wallet.locked_coins -= refund_amt
        wallet.available_coins += refund_amt
        wallet.save(update_fields=['available_coins', 'locked_coins', 'updated_at'])

        WalletTransaction.objects.create(
            wallet=wallet,
            user=user,
            transaction_type=WalletTransaction.TransactionType.UNLOCK,
            category=WalletTransaction.Category.REFUND,
            amount=refund_amt,
            available_balance_before=avail_before,
            available_balance_after=wallet.available_coins,
            locked_balance_before=locked_before,
            locked_balance_after=wallet.locked_coins,
            reference_id=reference_id,
            description=description[:255],
            performed_by=user,
        )
        return wallet

