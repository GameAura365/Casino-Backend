"""URL routes for Live Cricket Data."""
from django.urls import path

from .views import (
    AdminCricketMatchesView,
    CricketMatchDetailView,
    CricketMatchesView,
    CricketScoresView,
)

app_name = 'cricket'

urlpatterns = [
    path('matches/', CricketMatchesView.as_view(), name='cricket-matches'),
    path('scores/', CricketScoresView.as_view(), name='cricket-scores'),
    path('matches/<str:match_id>/', CricketMatchDetailView.as_view(), name='cricket-match-detail'),
    path('admin/matches/', AdminCricketMatchesView.as_view(), name='cricket-admin-matches'),
]

