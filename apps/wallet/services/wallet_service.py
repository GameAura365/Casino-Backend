"""
Wallet Business Logic Service.
Handles coin credit, debit, lock, unlock, and deadlock-free transfers.
Delegates persistence to WalletRepository and TransactionRepository.
"""
from decimal import Decimal
from django.db import transaction
from core.exceptions import InsufficientBalanceException, WalletFrozenException, ValidationException
from apps.wallet.models import Wallet, WalletTransaction
from apps.wallet.repositories import WalletRepository, TransactionRepository


class WalletService:
    """Service handling core coin balance and ledger transactions."""

    @classmethod
    def get_or_create_wallet(cls, user, lock: bool = False) -> Wallet:
        return WalletRepository.get_or_create_wallet(user, lock=lock)

    @classmethod
    @transaction.atomic
    def credit_coins(
        cls,
        user,
        amount: Decimal,
        category: str = WalletTransaction.Category.DEPOSIT,
        description: str = "",
        reference_id: str = "",
        performed_by = None,
    ) -> tuple[Wallet, WalletTransaction]:
        """Credits coins to user's available balance and records immutable ledger entry."""
        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            raise ValidationException(message="Credit amount must be greater than zero.")

        wallet = WalletRepository.get_by_user(user, lock=True)
        if wallet.is_locked:
            raise WalletFrozenException(message="Wallet is frozen. Cannot credit coins.")

        avail_before = wallet.available_coins
        locked_before = wallet.locked_coins

        wallet.available_coins += amount
        wallet.save(update_fields=['available_coins', 'updated_at'])

        tx = TransactionRepository.create_ledger_entry(
            wallet=wallet,
            user=user,
            transaction_type=WalletTransaction.TransactionType.CREDIT,
            category=category,
            amount=amount,
            available_balance_before=avail_before,
            available_balance_after=wallet.available_coins,
            locked_balance_before=locked_before,
            locked_balance_after=locked_before,
            reference_id=str(reference_id),
            description=description.strip() or f"Credit of {amount} coins",
            performed_by=performed_by or user,
        )
        return wallet, tx

    @classmethod
    @transaction.atomic
    def debit_coins(
        cls,
        user,
        amount: Decimal,
        category: str = WalletTransaction.Category.WITHDRAWAL,
        description: str = "",
        reference_id: str = "",
        performed_by = None,
    ) -> tuple[Wallet, WalletTransaction]:
        """Debits coins from user's available balance with strict balance check."""
        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            raise ValidationException(message="Debit amount must be greater than zero.")

        wallet = WalletRepository.get_by_user(user, lock=True)
        if wallet.is_locked:
            raise WalletFrozenException(message="Wallet is frozen. Cannot debit coins.")

        if wallet.available_coins < amount:
            raise InsufficientBalanceException(message=f"Insufficient balance. Available: {wallet.available_coins}, Required: {amount}")

        avail_before = wallet.available_coins
        locked_before = wallet.locked_coins

        wallet.available_coins -= amount
        wallet.save(update_fields=['available_coins', 'updated_at'])

        tx = TransactionRepository.create_ledger_entry(
            wallet=wallet,
            user=user,
            transaction_type=WalletTransaction.TransactionType.DEBIT,
            category=category,
            amount=amount,
            available_balance_before=avail_before,
            available_balance_after=wallet.available_coins,
            locked_balance_before=locked_before,
            locked_balance_after=locked_before,
            reference_id=str(reference_id),
            description=description.strip() or f"Debit of {amount} coins",
            performed_by=performed_by or user,
        )
        return wallet, tx

    @classmethod
    @transaction.atomic
    def lock_coins(
        cls,
        user,
        amount: Decimal,
        category: str = WalletTransaction.Category.GAME_BET,
        description: str = "",
        reference_id: str = "",
        performed_by = None,
    ) -> tuple[Wallet, WalletTransaction]:
        """Reserves coins from available to locked balance."""
        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            raise ValidationException(message="Lock amount must be greater than zero.")

        wallet = WalletRepository.get_by_user(user, lock=True)
        if wallet.is_locked:
            raise WalletFrozenException(message="Wallet is frozen. Cannot lock coins.")

        if wallet.available_coins < amount:
            raise InsufficientBalanceException(message=f"Insufficient balance to lock coins. Available: {wallet.available_coins}, Required: {amount}")

        avail_before = wallet.available_coins
        locked_before = wallet.locked_coins

        wallet.available_coins -= amount
        wallet.locked_coins += amount
        wallet.save(update_fields=['available_coins', 'locked_coins', 'updated_at'])

        tx = TransactionRepository.create_ledger_entry(
            wallet=wallet,
            user=user,
            transaction_type=WalletTransaction.TransactionType.LOCK,
            category=category,
            amount=amount,
            available_balance_before=avail_before,
            available_balance_after=wallet.available_coins,
            locked_balance_before=locked_before,
            locked_balance_after=wallet.locked_coins,
            reference_id=str(reference_id),
            description=description.strip() or f"Locked {amount} coins",
            performed_by=performed_by or user,
        )
        return wallet, tx

    @classmethod
    @transaction.atomic
    def unlock_coins(
        cls,
        user,
        amount: Decimal,
        category: str = WalletTransaction.Category.REFUND,
        description: str = "",
        reference_id: str = "",
        performed_by = None,
    ) -> tuple[Wallet, WalletTransaction]:
        """Releases locked coins back to available balance."""
        amount = Decimal(str(amount))
        if amount <= Decimal('0.00'):
            raise ValidationException(message="Unlock amount must be greater than zero.")

        wallet = WalletRepository.get_by_user(user, lock=True)
        if wallet.locked_coins < amount:
            raise InsufficientBalanceException(message=f"Insufficient locked balance to release. Locked: {wallet.locked_coins}, Requested: {amount}")

        avail_before = wallet.available_coins
        locked_before = wallet.locked_coins

        wallet.locked_coins -= amount
        wallet.available_coins += amount
        wallet.save(update_fields=['available_coins', 'locked_coins', 'updated_at'])

        tx = TransactionRepository.create_ledger_entry(
            wallet=wallet,
            user=user,
            transaction_type=WalletTransaction.TransactionType.UNLOCK,
            category=category,
            amount=amount,
            available_balance_before=avail_before,
            available_balance_after=wallet.available_coins,
            locked_balance_before=locked_before,
            locked_balance_after=wallet.locked_coins,
            reference_id=str(reference_id),
            description=description.strip() or f"Unlocked {amount} coins",
            performed_by=performed_by or user,
        )
        return wallet, tx

    @classmethod
    @transaction.atomic
    def transfer_coins(
        cls,
        sender,
        receiver,
        amount: Decimal,
        description: str = "",
        reference_id: str = "",
        performed_by = None,
    ) -> tuple[Wallet, Wallet, WalletTransaction, WalletTransaction]:
        """Transfers coins between two users acquiring row-locks in ID order to strictly prevent deadlocks."""
        from apps.wallets.services import WalletService as LegacyWalletService
        return LegacyWalletService.transfer_coins(
            sender=sender,
            receiver=receiver,
            amount=amount,
            description=description,
            reference_id=reference_id,
            performed_by=performed_by,
        )

    @classmethod
    @transaction.atomic
    def transfer_locked_coins(
        cls,
        sender,
        receiver,
        amount: Decimal,
        description: str = "",
        reference_id: str = "",
        performed_by = None,
    ) -> tuple[Wallet, Wallet, WalletTransaction, WalletTransaction]:
        """Transfers reserved (locked) coins from sender to receiver's available coins upon sell approval."""
        from apps.wallets.services import WalletService as LegacyWalletService
        return LegacyWalletService.transfer_locked_coins(
            sender=sender,
            receiver=receiver,
            amount=amount,
            description=description,
            reference_id=reference_id,
            performed_by=performed_by,
        )

