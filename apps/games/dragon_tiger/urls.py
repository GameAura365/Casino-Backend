"""
Dragon Tiger URL Routing.
"""
from django.urls import path
from .views import (
    DragonTigerEnterRoomView,
    DragonTigerPlaceBetView,
    DragonTigerConfirmBetView,
    DragonTigerDealView,
    DragonTigerResultView,
    DragonTigerHistoryView,
    DragonTigerLeaderboardView,
)

app_name = 'dragon_tiger'

urlpatterns = [
    path('enter-room/', DragonTigerEnterRoomView.as_view(), name='enter-room'),
    path('place-bet/', DragonTigerPlaceBetView.as_view(), name='place-bet'),
    path('confirm-bet/', DragonTigerConfirmBetView.as_view(), name='confirm-bet'),
    path('deal/', DragonTigerDealView.as_view(), name='deal'),
    path('result/<int:round_id>/', DragonTigerResultView.as_view(), name='result'),
    path('history/', DragonTigerHistoryView.as_view(), name='history'),
    path('leaderboard/', DragonTigerLeaderboardView.as_view(), name='leaderboard'),
]

