"""
Dragon Tiger URL Routing.
"""
from django.urls import path
from .views import (
    DragonTigerEnterRoomView,
    DragonTigerPlaceBetView,
    DragonTigerConfirmBetView,
    DragonTigerUpdateBetView,
    DragonTigerDealView,
    DragonTigerResultView,
    DragonTigerHistoryView,
    DragonTigerLeaderboardView,
    DragonTigerRoomListView,
    DragonTigerLeaveRoomView,
    DragonTigerDealNowView,
    DragonTigerLiveStateView,
)

app_name = 'dragon_tiger'

urlpatterns = [
    path('rooms/', DragonTigerRoomListView.as_view(), name='rooms'),
    path('enter-room/', DragonTigerEnterRoomView.as_view(), name='enter-room'),
    path('leave-room/', DragonTigerLeaveRoomView.as_view(), name='leave-room'),
    path('place-bet/', DragonTigerPlaceBetView.as_view(), name='place-bet'),
    path('confirm-bet/', DragonTigerConfirmBetView.as_view(), name='confirm-bet'),
    path('update-bet/', DragonTigerUpdateBetView.as_view(), name='update-bet'),
    path('deal/', DragonTigerDealView.as_view(), name='deal'),
    path('deal-now/', DragonTigerDealNowView.as_view(), name='deal-now'),
    path('state/', DragonTigerLiveStateView.as_view(), name='live-state'),
    path('result/<int:round_id>/', DragonTigerResultView.as_view(), name='result'),
    path('history/', DragonTigerHistoryView.as_view(), name='history'),
    path('leaderboard/', DragonTigerLeaderboardView.as_view(), name='leaderboard'),
]

