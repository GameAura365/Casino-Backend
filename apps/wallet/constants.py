"""
Wallet Domain Constants.
"""
from core.constants import CoinStatus, TransactionCategory


class WalletConstants:
    MIN_PURCHASE_AMOUNT = 10.00
    MIN_SELLING_AMOUNT = 50.00
    MAX_TRANSACTION_AMOUNT = 1000000.00


class TransactionType:
    CREDIT = 'CREDIT'
    DEBIT = 'DEBIT'
    LOCK = 'LOCK'
    UNLOCK = 'UNLOCK'


class RequestStatus:
    PENDING = 'PENDING'
    APPROVED = 'APPROVED'
    REJECTED = 'REJECTED'
    CANCELLED = 'CANCELLED'

