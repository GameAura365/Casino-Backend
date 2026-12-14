"""URL routes for Sportradar Live Cricket Data & Betting."""
from django.urls import path

from .views import (
    AdminCricketMatchesView,
    CricketBetListView,
    CricketBetPlaceView,
    CricketMatchDetailView,
    CricketMatchesView,
    CricketScoresView,
)

app_name = 'cricket'

urlpatterns = [
    path('matches/', CricketMatchesView.as_view(), name='cricket-matches'),
    path('scores/', CricketScoresView.as_view(), name='cricket-scores'),
    path('bets/', CricketBetListView.as_view(), name='cricket-bets-list'),
    path('bets/place/', CricketBetPlaceView.as_view(), name='cricket-bets-place'),
    path('matches/<str:match_id>/', CricketMatchDetailView.as_view(), name='cricket-match-detail'),
    path('admin/matches/', AdminCricketMatchesView.as_view(), name='cricket-admin-matches'),
]
