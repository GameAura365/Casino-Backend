"""URL routes for Live Football Data."""
from django.urls import path

from .views import (
    AdminFootballMatchesView,
    FootballMatchDetailView,
    FootballMatchesView,
)

app_name = 'football'

urlpatterns = [
    path('matches/', FootballMatchesView.as_view(), name='football-matches'),
    path('matches/<str:match_id>/', FootballMatchDetailView.as_view(), name='football-match-detail'),
    path('admin/matches/', AdminFootballMatchesView.as_view(), name='football-admin-matches'),
]

