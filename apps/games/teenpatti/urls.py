"""
Teen Patti URL Routing.
"""
from django.urls import path
from .views import (
    JoinRoomView,
    PlaceBetView,
    DealView,
    CallView,
    RaiseView,
    SeeCardsView,
    PackView,
    ShowView,
    SideShowView,
    GameStateView,
    GameResultView,
    SettleTableView,
    TeenPattiRoomListView,
    TeenPattiLeaveRoomView,
    TeenPattiHistoryView,
)

app_name = 'teenpatti'

urlpatterns = [
    path('rooms/', TeenPattiRoomListView.as_view(), name='rooms'),
    path('join-room/', JoinRoomView.as_view(), name='join-room'),
    path('leave-room/', TeenPattiLeaveRoomView.as_view(), name='leave-room'),
    path('history/', TeenPattiHistoryView.as_view(), name='history'),
    path('place-bet/', PlaceBetView.as_view(), name='place-bet'),
    path('deal/', DealView.as_view(), name='deal'),
    path('call/', CallView.as_view(), name='call'),
    path('raise/', RaiseView.as_view(), name='raise'),
    path('see-cards/', SeeCardsView.as_view(), name='see-cards'),
    path('pack/', PackView.as_view(), name='pack'),
    path('show/', ShowView.as_view(), name='show'),
    path('side-show/', SideShowView.as_view(), name='side-show'),
    path('game-state/', GameStateView.as_view(), name='game-state'),
    path('result/', GameResultView.as_view(), name='result'),
    path('settle-table/', SettleTableView.as_view(), name='settle-table'),
]

