"""URL routes for Sports Data (Betfair Vendor API — 12 Documented Endpoints), Betting, and Live Video Streaming."""
from django.urls import path

from .views import (
    AdminSportsMatchVisibilityView,
    AdminSportsMatchesView,
    BetfairVendorProxyView,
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

    # Direct Betfair Vendor proxy routes (all 12 documented endpoints)
    path('vendor/events/', BetfairVendorProxyView.as_view(endpoint_key='eventList'), name='vendor-event-list'),
    path('vendor/series/', BetfairVendorProxyView.as_view(endpoint_key='seriesList'), name='vendor-series-list'),
    path('vendor/matches/', BetfairVendorProxyView.as_view(endpoint_key='matchList'), name='vendor-match-list'),
    path('vendor/markets/', BetfairVendorProxyView.as_view(endpoint_key='marketList'), name='vendor-market-list'),
    path('vendor/odds/', BetfairVendorProxyView.as_view(endpoint_key='betfairOdds'), name='vendor-betfair-odds'),
    path('vendor/bookmaker-fancy/', BetfairVendorProxyView.as_view(endpoint_key='bookmakerFancy'), name='vendor-bookmaker-fancy'),
    path('vendor/results/', BetfairVendorProxyView.as_view(endpoint_key='betfairResults'), name='vendor-betfair-results'),
    path('vendor/fancy-result/', BetfairVendorProxyView.as_view(endpoint_key='fancyResult'), name='vendor-fancy-result'),
    path('vendor/racing/series/', BetfairVendorProxyView.as_view(endpoint_key='racingSeriesList'), name='vendor-racing-series'),
    path('vendor/racing/matches/', BetfairVendorProxyView.as_view(endpoint_key='racingMatchList'), name='vendor-racing-matches'),
    path('vendor/racing/markets/', BetfairVendorProxyView.as_view(endpoint_key='racingMarketList'), name='vendor-racing-markets'),
    path('vendor/racing/odds/', BetfairVendorProxyView.as_view(endpoint_key='betfairRacingOdds'), name='vendor-racing-odds'),

    # Sport-specific feeds powered strictly by Betfair Vendor API
    path('cricket/', SportMatchListView.as_view(sport_key='cricket'), name='cricket-matches'),
    path('cricket/<str:event_id>/', SportMatchDetailView.as_view(sport_key='cricket'), name='cricket-detail'),
    path('football/', SportMatchListView.as_view(sport_key='football'), name='football-matches'),
    path('football/<str:event_id>/', SportMatchDetailView.as_view(sport_key='football'), name='football-detail'),
    path('tennis/', SportMatchListView.as_view(sport_key='tennis'), name='tennis-matches'),
    path('tennis/<str:event_id>/', SportMatchDetailView.as_view(sport_key='tennis'), name='tennis-detail'),
    path('horse-racing/', SportMatchListView.as_view(sport_key='horse-racing'), name='horse-racing-matches'),
    path('horse-racing/<str:event_id>/', SportMatchDetailView.as_view(sport_key='horse-racing'), name='horse-racing-detail'),
    path('greyhound/', SportMatchListView.as_view(sport_key='greyhound'), name='greyhound-matches'),
    path('greyhound/<str:event_id>/', SportMatchDetailView.as_view(sport_key='greyhound'), name='greyhound-detail'),

    path('bets/place/', SportsBetPlaceView.as_view(), name='sports-bets-place'),
    path('bets/settle/', SportsBetSettleView.as_view(), name='sports-bets-settle'),
    path('bets/', SportsBetListView.as_view(), name='sports-bets-list'),
    path('admin/settle/', SportsBetAdminSettleView.as_view(), name='sports-bets-admin-settle'),
    path('admin/matches/', AdminSportsMatchesView.as_view(), name='sports-admin-matches'),
    path('admin/matches/<str:sport_key>/', AdminSportsMatchesView.as_view(), name='sports-admin-matches-by-sport'),
    path(
        'admin/matches/<str:event_id>/visibility/',
        AdminSportsMatchVisibilityView.as_view(),
        name='sports-admin-match-visibility',
    ),

    path('events/', SportsEventListView.as_view(), name='sports-events-list'),
    path('events/<str:event_id>/', SportsEventDetailView.as_view(), name='sports-event-detail'),
    path('events/<str:event_id>/stream/', SportsEventStreamView.as_view(), name='sports-event-stream'),
]
