"""URL routes for Betfair Vendor Sports APIs (Cricket, Football, Tennis) and Video Streaming."""
from django.urls import path

from .views import (
    BetfairOddsView,
    BetfairResultsView,
    SportVendorMatchDetailView,
    SportVendorMatchListView,
    SportsBetAdminSettleView,
    SportsBetListView,
    SportsBetPlaceView,
    SportsBetSettleView,
    SportsEventDetailView,
    SportsEventListView,
    SportsEventStreamView,
    VendorEventListView,
)

app_name = 'sports'

urlpatterns = [
    # Betfair Vendor APIs (https://vendorapi.tresting.com/v3/)
    path('vendor/events/', VendorEventListView.as_view(), name='vendor-event-list'),
    path('odds/', BetfairOddsView.as_view(), name='vendor-odds'),
    path('results/', BetfairResultsView.as_view(), name='vendor-results'),

    # Per-Sport Normalized Endpoints
    path('cricket/', SportVendorMatchListView.as_view(sport_key='cricket'), name='cricket-matches'),
    path('cricket/<str:event_id>/', SportVendorMatchDetailView.as_view(sport_key='cricket'), name='cricket-detail'),
    path('football/', SportVendorMatchListView.as_view(sport_key='football'), name='football-matches'),
    path('football/<str:event_id>/', SportVendorMatchDetailView.as_view(sport_key='football'), name='football-detail'),
    path('tennis/', SportVendorMatchListView.as_view(sport_key='tennis'), name='tennis-matches'),
    path('tennis/<str:event_id>/', SportVendorMatchDetailView.as_view(sport_key='tennis'), name='tennis-detail'),

    # Sports Bet Placement & Settlement Endpoints
    path('bets/place/', SportsBetPlaceView.as_view(), name='sports-bets-place'),
    path('bets/settle/', SportsBetSettleView.as_view(), name='sports-bets-settle'),
    path('bets/', SportsBetListView.as_view(), name='sports-bets-list'),
    path('admin/settle/', SportsBetAdminSettleView.as_view(), name='sports-bets-admin-settle'),

    # Separate Authorized Video Streaming Endpoints
    path('events/', SportsEventListView.as_view(), name='sports-events-list'),
    path('events/<str:event_id>/', SportsEventDetailView.as_view(), name='sports-event-detail'),
    path('events/<str:event_id>/stream/', SportsEventStreamView.as_view(), name='sports-event-stream'),
]
