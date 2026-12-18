"""URL routes for Sports Data (Cricket Database, Football/Tennis providers), Betting, and Live Video Streaming."""
from django.urls import path

from .views import (
    CricketPlayerStatsView,
    CricketSearchView,
    CricketUsageView,
    SportMatchDetailView,
    SportMatchListView,
    SportsBetAdminSettleView,
    SportsBetListView,
    SportsBetPlaceView,
    SportsBetSettleView,
    SportsEventDetailView,
    SportsEventListView,
    SportsEventStreamView,
    SportsProvidersStatusView,
)

app_name = 'sports'

urlpatterns = [
    path('providers/status/', SportsProvidersStatusView.as_view(), name='sports-providers-status'),
    path('cricket/usage/', CricketUsageView.as_view(), name='cricket-usage'),
    path('cricket/search/', CricketSearchView.as_view(), name='cricket-search'),
    path('cricket/players/<str:player_slug>/', CricketPlayerStatsView.as_view(), name='cricket-player-stats'),

    path('cricket/', SportMatchListView.as_view(sport_key='cricket'), name='cricket-matches'),
    path('cricket/<str:event_id>/', SportMatchDetailView.as_view(sport_key='cricket'), name='cricket-detail'),
    path('football/', SportMatchListView.as_view(sport_key='football'), name='football-matches'),
    path('football/<str:event_id>/', SportMatchDetailView.as_view(sport_key='football'), name='football-detail'),
    path('tennis/', SportMatchListView.as_view(sport_key='tennis'), name='tennis-matches'),
    path('tennis/<str:event_id>/', SportMatchDetailView.as_view(sport_key='tennis'), name='tennis-detail'),

    path('bets/place/', SportsBetPlaceView.as_view(), name='sports-bets-place'),
    path('bets/settle/', SportsBetSettleView.as_view(), name='sports-bets-settle'),
    path('bets/', SportsBetListView.as_view(), name='sports-bets-list'),
    path('admin/settle/', SportsBetAdminSettleView.as_view(), name='sports-bets-admin-settle'),

    path('events/', SportsEventListView.as_view(), name='sports-events-list'),
    path('events/<str:event_id>/', SportsEventDetailView.as_view(), name='sports-event-detail'),
    path('events/<str:event_id>/stream/', SportsEventStreamView.as_view(), name='sports-event-stream'),
]
