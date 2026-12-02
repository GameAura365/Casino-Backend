"""
Rummy Wallet Views:
- GET /api/wallet/balance
- GET /api/wallet/history
- POST /api/rummy/table/buy-in/
- POST /api/rummy/table/settle-win/
"""
from decimal import Decimal
import re
from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from apps.games.rummy.repositories import RummyWalletRepository
from apps.games.rummy.serializers import RummyWalletTransactionSerializer
from apps.wallets.models import WalletTransaction
from apps.wallets.services import WalletService
from apps.games.services.game_config_guard import GameConfigGuard
from apps.agents.commission_service import AgentCommissionService
from .base import RummyBaseAPIView


def _resolve_rummy_user(request):
    if request.user and request.user.is_authenticated:
        return request.user
    UserModel = get_user_model()
    username = str(request.data.get('username') or request.query_params.get('username') or '').strip()
    mobile = re.sub(r'\D', '', str(request.data.get('mobile_number') or request.query_params.get('mobile_number') or '').strip())
    u = None
    if username:
        u = UserModel.objects.filter(username__iexact=username).first()
    if u is None and len(mobile) >= 10:
        u = UserModel.objects.filter(phone__endswith=mobile[-10:]).first()
    return u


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


class RummyTableBuyInView(RummyBaseAPIView):
    """POST /api/rummy/table/buy-in/: Atomically deduct table buy-in from user's MySQL wallet."""
    permission_classes = [AllowAny]

    def post(self, request):
        req_user = _resolve_rummy_user(request)
        if req_user is None:
            return Response({'success': False, 'message': 'Authentication credentials were not provided.'}, status=status.HTTP_401_UNAUTHORIZED)

        amount_raw = request.data.get('bet_amount') or request.data.get('amount')
        round_id = str(request.data.get('round_id') or '').strip()
        try:
            amount = Decimal(str(amount_raw))
        except Exception:
            return Response({'success': False, 'message': 'Invalid bet_amount.'}, status=status.HTTP_400_BAD_REQUEST)

        if amount <= Decimal('0.00'):
            return Response({'success': False, 'message': 'Bet amount must be greater than zero.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            GameConfigGuard.validate_game_bet('rummy', amount)
        except Exception as exc:
            return Response({'success': False, 'message': getattr(exc, 'message', str(exc))}, status=status.HTTP_400_BAD_REQUEST)

        # Explicit balance pre-check for a clear, user-facing message. The
        # atomic debit below still enforces this under a row lock.
        wallet = WalletService.get_or_create_wallet(req_user)
        if amount > wallet.available_coins:
            return Response({
                'success': False,
                'message': (
                    f"Insufficient coins. Your available Rummy balance is "
                    f"{wallet.available_coins} coins, but this table requires {amount} coins."
                ),
                'data': {'available_coins': str(wallet.available_coins), 'required_coins': str(amount)},
            }, status=status.HTTP_400_BAD_REQUEST)

        ref = round_id or f"RUMMY-BUYIN-{req_user.id}"
        try:
            wallet, tx = RummyWalletRepository.deduct_bet(
                user=req_user,
                amount=amount,
                game_id=ref,
                room_name='Rummy Table',
            )
        except Exception as exc:
            return Response({'success': False, 'message': getattr(exc, 'message', str(exc))}, status=status.HTTP_400_BAD_REQUEST)
        return Response({
            'success': True,
            'data': {
                'round_id': ref,
                'bet_amount': str(amount),
                'wallet_balance': float(wallet.available_coins),
                'transaction_id': str(tx.id),
            },
        }, status=status.HTTP_200_OK)


class RummyTableSettleWinView(RummyBaseAPIView):
    """POST /api/rummy/table/settle-win/: Idempotently credit Rummy winnings to user's MySQL wallet."""
    permission_classes = [AllowAny]

    def post(self, request):
        req_user = _resolve_rummy_user(request)
        if req_user is None:
            return Response({'success': False, 'message': 'Authentication credentials were not provided.'}, status=status.HTTP_401_UNAUTHORIZED)

        win_raw = request.data.get('win_amount') or request.data.get('amount')
        round_id = str(request.data.get('round_id') or '').strip()
        if not round_id:
            return Response({'success': False, 'message': 'round_id is required.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            win_amount = Decimal(str(win_raw))
        except Exception:
            return Response({'success': False, 'message': 'Invalid win_amount.'}, status=status.HTTP_400_BAD_REQUEST)

        if win_amount <= Decimal('0.00'):
            wallet = WalletService.get_or_create_wallet(req_user)
            return Response({'success': True, 'data': {'wallet_balance': float(wallet.available_coins), 'net_payout': 0.0}})

        # Require a matching GAME_BET transaction for this round_id and cap payout to max 6-player pot
        bet_tx = WalletTransaction.objects.filter(
            user=req_user,
            transaction_type=WalletTransaction.TransactionType.DEBIT,
            category=WalletTransaction.Category.GAME_BET,
            reference_id=round_id,
        ).first()
        if not bet_tx:
            return Response(
                {'success': False, 'message': 'No matching buy-in transaction found for this round.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        max_payout = bet_tx.amount * Decimal('6')
        if win_amount > max_payout:
            return Response(
                {'success': False, 'message': 'win_amount exceeds maximum table pot.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Idempotency guard: prevent duplicate credit for the same round_id
        already = WalletTransaction.objects.filter(
            user=req_user,
            transaction_type=WalletTransaction.TransactionType.CREDIT,
            category=WalletTransaction.Category.GAME_WIN,
            reference_id=round_id,
        ).exists()
        if already:
            wallet = WalletService.get_or_create_wallet(req_user)
            return Response({
                'success': True,
                'data': {
                    'round_id': round_id,
                    'wallet_balance': float(wallet.available_coins),
                    'already_settled': True,
                },
            })

        dist = AgentCommissionService.distribute_win_with_commission(
            user=req_user,
            gross_payout=win_amount,
            reference_id=round_id,
            description=f"Rummy Table Win ({round_id})",
            category=WalletTransaction.Category.GAME_WIN,
        )
        return Response({
            'success': True,
            'data': {
                'round_id': round_id,
                'gross_payout': float(dist['gross_payout']),
                'commission_deducted': float(dist['commission_amount']),
                'net_payout': float(dist['net_user_payout']),
                'wallet_balance': float(dist['user_wallet'].available_coins),
            },
        }, status=status.HTTP_200_OK)


class RummyTableActionView(RummyBaseAPIView):
    """POST /api/rummy/table/action/: Record and validate Rummy table gameplay actions (draw, discard, declare, drop)."""

    ALLOWED_ACTIONS = {'draw_closed', 'draw_open', 'discard', 'declare', 'drop'}

    def post(self, request):
        action = str(request.data.get('action') or '').strip().lower()
        round_id = str(request.data.get('round_id') or '').strip()
        card = request.data.get('card')

        if action not in self.ALLOWED_ACTIONS:
            return Response(
                {'success': False, 'message': f"Invalid action '{action}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not round_id:
            return Response(
                {'success': False, 'message': 'round_id is required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        wallet = WalletService.get_or_create_wallet(request.user)
        return Response({
            'success': True,
            'data': {
                'round_id': round_id,
                'action': action,
                'card': card,
                'wallet_balance': float(wallet.available_coins),
            },
        }, status=status.HTTP_200_OK)

