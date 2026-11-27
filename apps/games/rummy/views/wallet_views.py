"""
Rummy Wallet Views:
- GET /api/wallet/balance
- GET /api/wallet/history
"""
from rest_framework import status
from rest_framework.response import Response
from apps.games.rummy.repositories import RummyWalletRepository
from apps.games.rummy.serializers import RummyWalletTransactionSerializer
from .base import RummyBaseAPIView


class RummyWalletBalanceView(RummyBaseAPIView):
    """GET /api/wallet/balance"""

    def get(self, request):
        data = RummyWalletRepository.get_balance(request.user)
        return Response({'success': True, 'data': data}, status=status.HTTP_200_OK)


class RummyWalletHistoryView(RummyBaseAPIView):
    """GET /api/wallet/history"""

    def get(self, request):
        limit = min(int(request.query_params.get('limit', 50)), 200)
        txs = RummyWalletRepository.get_history(request.user, limit=limit)
        return Response({
            'success': True,
            'transactions': RummyWalletTransactionSerializer(txs, many=True).data,
        }, status=status.HTTP_200_OK)

