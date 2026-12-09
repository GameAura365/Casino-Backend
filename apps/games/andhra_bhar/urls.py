"""
Andhra Bhar URL Configuration.
"""
from django.urls import path
from .views.andhra_bhar_views import (
    CreateGameView,
    UpdateGameBetView,
    GameStatusView,
    GameResultView,
    GameHistoryView,
    AndhraBharRoomListView,
)

app_name = 'andhra_bhar'

urlpatterns = [
    path('rooms/', AndhraBharRoomListView.as_view(), name='rooms'),
    path('create/', CreateGameView.as_view(), name='create'),
    path('history/', GameHistoryView.as_view(), name='history'),
    path('<str:game_id>/', GameStatusView.as_view(), name='status'),
    path('<str:game_id>/status/', GameStatusView.as_view(), name='status-explicit'),
    path('<str:game_id>/update-bet/', UpdateGameBetView.as_view(), name='update-bet'),
    path('<str:game_id>/result/', GameResultView.as_view(), name='result'),
]

