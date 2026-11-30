"""
URL routing configuration for the Wallets app.
"""
from django.urls import path
from .views import (
    WalletBalanceView,
    UserWalletBalanceAdminView,
    CreditCoinsView,
    DebitCoinsView,
    LockCoinsView,
    UnlockCoinsView,
    TransferCoinsView,
    WalletTransactionHistoryView,
    UserCoinPurchaseRequestListCreateView,
    UserCoinPurchaseRequestDetailView,
    AgentApproveCoinPurchaseRequestView,
    AgentRejectCoinPurchaseRequestView,
    UserCancelCoinPurchaseRequestView,
    UserCoinSellingRequestListCreateView,
    UserCoinSellingRequestDetailView,
    AgentApproveCoinSellingRequestView,
    AgentConfirmPaymentCoinSellingRequestView,
    AgentRejectCoinSellingRequestView,
    UserCancelCoinSellingRequestView,
)

app_name = 'wallets'

urlpatterns = [
    # 2. Get wallet balance
    path('balance/', WalletBalanceView.as_view(), name='wallet-balance'),
    path('me/', WalletBalanceView.as_view(), name='wallet-me'),
    path('users/<int:user_id>/balance/', UserWalletBalanceAdminView.as_view(), name='user-wallet-balance-admin'),

    # 3. Credit coins
    path('credit/', CreditCoinsView.as_view(), name='wallet-credit'),

    # 4. Debit coins
    path('debit/', DebitCoinsView.as_view(), name='wallet-debit'),

    # 5. Lock coins
    path('lock/', LockCoinsView.as_view(), name='wallet-lock'),

    # 6. Unlock coins
    path('unlock/', UnlockCoinsView.as_view(), name='wallet-unlock'),

    # P2P / Agent-Player Coin Transfer
    path('transfer/', TransferCoinsView.as_view(), name='wallet-transfer'),

    # 9. Complete transaction history / auditable ledger
    path('transactions/', WalletTransactionHistoryView.as_view(), name='wallet-transactions-history'),

    # ========================================================================
    # User Coin Purchase Request Module (Player -> Agent Workflow)
    # ========================================================================
    # Submit purchase request (Player) / List purchase requests (Player/Agent/Admin)
    path('purchase-requests/', UserCoinPurchaseRequestListCreateView.as_view(), name='coin-purchase-requests-list-create'),
    path('deposit-request/', UserCoinPurchaseRequestListCreateView.as_view(), name='coin-deposit-request-alias'),
    path('deposit-requests/', UserCoinPurchaseRequestListCreateView.as_view(), name='coin-deposit-requests-alias'),

    # View individual purchase request details
    path('purchase-requests/<int:request_id>/', UserCoinPurchaseRequestDetailView.as_view(), name='coin-purchase-request-detail'),
    path('purchase-requests/<str:request_id>/', UserCoinPurchaseRequestDetailView.as_view(), name='coin-purchase-request-detail-str'),

    # Agent verifies payment & approves request (Debits agent, credits player, writes 2 ledgers)
    path('purchase-requests/<int:request_id>/approve/', AgentApproveCoinPurchaseRequestView.as_view(), name='agent-approve-coin-purchase-request'),
    path('purchase-requests/<str:request_id>/approve/', AgentApproveCoinPurchaseRequestView.as_view(), name='agent-approve-coin-purchase-request-str'),

    # Agent rejects request (Records rejection reason, notifies player, no coins transferred)
    path('purchase-requests/<int:request_id>/reject/', AgentRejectCoinPurchaseRequestView.as_view(), name='agent-reject-coin-purchase-request'),
    path('purchase-requests/<str:request_id>/reject/', AgentRejectCoinPurchaseRequestView.as_view(), name='agent-reject-coin-purchase-request-str'),

    # Player cancels their own pending purchase request
    path('purchase-requests/<int:request_id>/cancel/', UserCancelCoinPurchaseRequestView.as_view(), name='user-cancel-coin-purchase-request'),
    path('purchase-requests/<str:request_id>/cancel/', UserCancelCoinPurchaseRequestView.as_view(), name='user-cancel-coin-purchase-request-str'),

    # ========================================================================
    # User Coin Selling Request Module (Player -> Agent Selling / Cashout Flow)
    # ========================================================================
    # Submit selling request (Player) / List selling requests (Player/Agent/Admin)
    path('selling-requests/', UserCoinSellingRequestListCreateView.as_view(), name='coin-selling-requests-list-create'),
    path('withdraw-request/', UserCoinSellingRequestListCreateView.as_view(), name='coin-withdraw-request-alias'),
    path('withdraw-requests/', UserCoinSellingRequestListCreateView.as_view(), name='coin-withdraw-requests-alias'),

    # View individual selling request details
    path('selling-requests/<int:request_id>/', UserCoinSellingRequestDetailView.as_view(), name='coin-selling-request-detail'),
    path('selling-requests/<str:request_id>/', UserCoinSellingRequestDetailView.as_view(), name='coin-selling-request-detail-str'),

    # Agent approves request (Transfers reserved coins to agent wallet)
    path('selling-requests/<int:request_id>/approve/', AgentApproveCoinSellingRequestView.as_view(), name='agent-approve-coin-selling-request'),
    path('selling-requests/<str:request_id>/approve/', AgentApproveCoinSellingRequestView.as_view(), name='agent-approve-coin-selling-request-str'),

    # Agent records external payment reference & payment confirmation (Status: PAYMENT_COMPLETED)
    path('selling-requests/<int:request_id>/confirm-payment/', AgentConfirmPaymentCoinSellingRequestView.as_view(), name='agent-confirm-payment-coin-selling-request'),
    path('selling-requests/<str:request_id>/confirm-payment/', AgentConfirmPaymentCoinSellingRequestView.as_view(), name='agent-confirm-payment-coin-selling-request-str'),

    # Agent rejects request (Unlocks reserved coins back to user available balance)
    path('selling-requests/<int:request_id>/reject/', AgentRejectCoinSellingRequestView.as_view(), name='agent-reject-coin-selling-request'),
    path('selling-requests/<str:request_id>/reject/', AgentRejectCoinSellingRequestView.as_view(), name='agent-reject-coin-selling-request-str'),

    # Player cancels pending selling request (Releases reserved coins)
    path('selling-requests/<int:request_id>/cancel/', UserCancelCoinSellingRequestView.as_view(), name='user-cancel-coin-selling-request'),
    path('selling-requests/<str:request_id>/cancel/', UserCancelCoinSellingRequestView.as_view(), name='user-cancel-coin-selling-request-str'),
]
