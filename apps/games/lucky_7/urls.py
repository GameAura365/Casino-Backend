"""
Lucky 7 URL Configuration.
"""
from django.urls import path
from .views import (
    PlaceLucky7BetView,
    UpdateLucky7BetView,
    Lucky7ResultView,
    Lucky7HistoryView,
    Lucky7RoomListView,
)

app_name = 'lucky_7'

urlpatterns = [
    path('rooms/', Lucky7RoomListView.as_view(), name='rooms'),
    path('place-bet/', PlaceLucky7BetView.as_view(), name='place-bet'),
    path('history/', Lucky7HistoryView.as_view(), name='history'),
    path('<str:bet_id>/update-bet/', UpdateLucky7BetView.as_view(), name='update-bet'),
    path('<str:bet_id>/result/', Lucky7ResultView.as_view(), name='result'),
]

