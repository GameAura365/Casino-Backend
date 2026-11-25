"""
Wallet Domain URL Configuration.
"""
from django.urls import path
from .views import (
    WalletBalanceView,
    WalletLedgerView,
    UserCoinPurchaseRequestView,
    UserCoinSellingRequestView,
    AgentUserCoinRequestsView,
    AgentApproveUserCoinRequestView,
    AgentRejectUserCoinRequestView,
)

app_name = 'wallet'

urlpatterns = [
    path('balance/', WalletBalanceView.as_view(), name='balance'),
    path('ledger/', WalletLedgerView.as_view(), name='ledger'),
    path('buy-coins/', UserCoinPurchaseRequestView.as_view(), name='buy-coins'),
    path('sell-coins/', UserCoinSellingRequestView.as_view(), name='sell-coins'),
    path('agent/requests/', AgentUserCoinRequestsView.as_view(), name='agent-requests'),
    path('agent/requests/<str:request_id>/approve/', AgentApproveUserCoinRequestView.as_view(), name='agent-request-approve'),
    path('agent/requests/<str:request_id>/reject/', AgentRejectUserCoinRequestView.as_view(), name='agent-request-reject'),
]

