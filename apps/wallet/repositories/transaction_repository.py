"""
Transaction Repository.
Encapsulates all database queries for ledger entries and transaction history.
"""
from apps.wallet.models import WalletTransaction, Transaction


class TransactionRepository:
    """Repository handling WalletTransaction ledger queries."""

    @classmethod
    def get_user_transactions(cls, user, limit: int = 50):
        """Returns paginated or limited ledger entries for a user."""
        return WalletTransaction.objects.filter(user=user).order_by('-created_at')[:limit]

    @classmethod
    def get_by_tx_id(cls, tx_id):
        return WalletTransaction.objects.filter(tx_id=tx_id).first()

    @classmethod
    def create_ledger_entry(cls, **kwargs) -> WalletTransaction:
        return WalletTransaction.objects.create(**kwargs)

