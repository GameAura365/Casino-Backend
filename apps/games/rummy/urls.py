"""
URL Routing for Real Money Rummy (`/api/rummy/...`).
Top-level exact aliases (`/api/rooms/join`, `/api/game/start`, etc.) are also wired in config/urls.py.
"""
from django.urls import path
from .views import (
    RummyDeclareGameView,
    RummyCheckDeclareView,
    RummyDiscardCardView,
    RummyDrawCardView,
    RummyDropGameView,
    RummyGameResultView,
    RummyGameStatusView,
    RummyMatchPlanView,
    RummyJoinRoomView,
    RummyLeaveRoomView,
    RummyRoomListView,
    RummyStartGameView,
    RummyStartNextGameView,
    RummyWalletBalanceView,
    RummyWalletHistoryView,
    RummyTableBuyInView,
    RummyTableStatusView,
    RummyTableCheckDeclareView,
    RummyTableSettleWinView,
    RummyTableActionView,
)

app_name = 'rummy'

urlpatterns = [
    path('rooms/', RummyRoomListView.as_view(), name='rooms-list'),
    path('rooms/join/', RummyJoinRoomView.as_view(), name='rooms-join'),
    path('rooms/leave/', RummyLeaveRoomView.as_view(), name='rooms-leave'),
    path('game/start/', RummyStartGameView.as_view(), name='game-start'),
    path('game/next/', RummyStartNextGameView.as_view(), name='game-next'),
    path('game/draw-card/', RummyDrawCardView.as_view(), name='game-draw-card'),
    path('game/discard-card/', RummyDiscardCardView.as_view(), name='game-discard-card'),
    path('game/declare/', RummyDeclareGameView.as_view(), name='game-declare'),
    path('game/check-declare/', RummyCheckDeclareView.as_view(), name='game-check-declare'),
    path('game/drop/', RummyDropGameView.as_view(), name='game-drop'),
    path('game/status/', RummyGameStatusView.as_view(), name='game-status'),
    path('game/result/', RummyGameResultView.as_view(), name='game-result'),
    path('wallet/balance/', RummyWalletBalanceView.as_view(), name='wallet-balance'),
    path('wallet/history/', RummyWalletHistoryView.as_view(), name='wallet-history'),
    path('table/buy-in/', RummyTableBuyInView.as_view(), name='table-buy-in'),
    path('table/status/', RummyTableStatusView.as_view(), name='table-status'),
    path('table/check-declare/', RummyTableCheckDeclareView.as_view(), name='table-check-declare'),
    path('table/settle-win/', RummyTableSettleWinView.as_view(), name='table-settle-win'),
    path('table/action/', RummyTableActionView.as_view(), name='table-action'),
    path('match-plan/', RummyMatchPlanView.as_view(), name='match-plan'),
]

