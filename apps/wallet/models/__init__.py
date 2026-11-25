"""
Wallet Domain Models Package.
Re-exports underlying models to preserve full database schema and migration compatibility.
"""
from apps.wallets.models import (
    Wallet,
    WalletTransaction,
    CoinPurchaseRequest,
    CoinSellingRequest,
)
from apps.transactions.models import Transaction

__all__ = [
    'Wallet',
    'WalletTransaction',
    'CoinPurchaseRequest',
    'CoinSellingRequest',
    'Transaction',
]

