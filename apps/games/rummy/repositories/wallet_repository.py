"""
Repository bridging Rummy domain operations with the platform's atomic WalletService.
"""
from decimal import Decimal
from apps.wallets.models import WalletTransaction
from apps.wallets.services import (
    WalletService,
    InsufficientBalanceException,
    WalletFrozenException,
)
from apps.games.rummy.exceptions import InsufficientWalletBalanceError


class RummyWalletRepository:
    """Thread-safe wallet operations for Rummy bets, prizes, and transaction history."""

    @staticmethod
    def get_balance(user) -> dict:
        wallet = WalletService.get_or_create_wallet(user, lock=False)
        return {
            'user_id': user.id,
            'username': user.username,
            'wallet_balance': str(wallet.available_coins),
            'available_coins': str(wallet.available_coins),
            'locked_coins': str(wallet.locked_coins),
            'total_balance': str(wallet.total_balance),
            'is_locked': wallet.is_locked,
        }

    @staticmethod
    def deduct_bet(user, amount: Decimal, game_id: str, room_name: str):
        try:
            wallet, tx = WalletService.debit_coins(
                user=user,
                amount=amount,
                category=WalletTransaction.Category.GAME_BET,
                description=f"Rummy entry bet in {room_name} (Game {game_id})",
                reference_id=str(game_id),
                performed_by=user,
            )
            return wallet, tx
        except InsufficientBalanceException as exc:
            raise InsufficientWalletBalanceError(
                "Insufficient wallet balance for this Rummy bet.",
                extra={'detail': exc.message_dict if hasattr(exc, 'message_dict') else str(exc)},
            )
        except WalletFrozenException as exc:
            raise InsufficientWalletBalanceError(str(exc), code='WALLET_FROZEN')

    @staticmethod
    def credit_prize(user, amount: Decimal, game_id: str, description: str):
        return WalletService.credit_coins(
            user=user,
            amount=amount,
            category=WalletTransaction.Category.GAME_WIN,
            description=description,
            reference_id=str(game_id),
            performed_by=user,
        )

    @staticmethod
    def refund_bet(user, amount: Decimal, game_id: str, description: str):
        return WalletService.credit_coins(
            user=user,
            amount=amount,
            category=WalletTransaction.Category.REFUND,
            description=description,
            reference_id=str(game_id),
            performed_by=user,
        )

    @staticmethod
    def get_history(user, limit: int = 50):
        return (
            WalletTransaction.objects
            .filter(user=user)
            .order_by('-created_at')[:limit]
        )

