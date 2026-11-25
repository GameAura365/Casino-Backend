"""
Wallet Repository.
Encapsulates all database queries and row-level locks for Wallet entity.
"""
from decimal import Decimal
from django.db import models
from apps.wallet.models import Wallet
from core.exceptions import EntityNotFoundException


class WalletRepository:
    """Repository handling Wallet queries."""

    @classmethod
    def get_by_user(cls, user, lock: bool = False) -> Wallet:
        """Retrieves wallet by user object. When lock=True, acquires row-level database lock."""
        if lock:
            wallet, _ = Wallet.objects.get_or_create(user=user)
            return Wallet.objects.select_for_update().get(id=wallet.id)
        wallet, _ = Wallet.objects.get_or_create(user=user)
        return wallet

    @classmethod
    def get_by_user_id(cls, user_id: int, lock: bool = False) -> Wallet:
        """Retrieves wallet by user ID."""
        try:
            if lock:
                return Wallet.objects.select_for_update().get(user_id=user_id)
            return Wallet.objects.get(user_id=user_id)
        except Wallet.DoesNotExist:
            raise EntityNotFoundException(message=f"Wallet for user ID {user_id} not found.")

    @classmethod
    def get_or_create_wallet(cls, user, lock: bool = False) -> Wallet:
        return cls.get_by_user(user, lock=lock)

    @classmethod
    def update_balance(cls, wallet: Wallet, available_delta: Decimal = Decimal('0.00'), locked_delta: Decimal = Decimal('0.00')) -> Wallet:
        """Applies balance delta to wallet in-place."""
        wallet.available_coins += available_delta
        wallet.locked_coins += locked_delta
        wallet.save(update_fields=['available_coins', 'locked_coins', 'updated_at'])
        return wallet

