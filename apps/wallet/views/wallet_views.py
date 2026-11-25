"""
Wallet Balance & Ledger Views.
Thin controller layer handling requests and responses for wallet coins.
"""
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated

from core.utils import standard_response
from apps.wallet.serializers import WalletSerializer, WalletTransactionSerializer
from apps.wallet.repositories import WalletRepository, TransactionRepository


class WalletBalanceView(APIView):
    """Retrieves authenticated user/agent wallet balance."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        wallet = WalletRepository.get_or_create_wallet(request.user)
        serializer = WalletSerializer(wallet)
        return standard_response(data=serializer.data, message="Wallet balance retrieved successfully")


class WalletLedgerView(APIView):
    """Retrieves transaction history for authenticated account."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        transactions = TransactionRepository.get_user_transactions(request.user)
        serializer = WalletTransactionSerializer(transactions, many=True)
        return standard_response(data=serializer.data, message="Ledger transactions retrieved successfully")

