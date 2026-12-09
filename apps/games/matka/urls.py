"""URL routing for Satta Matka."""
from django.urls import path
from apps.games.matka.views import (
    MatkaUserMarketListView,
    MatkaFeaturedMarketView,
    MatkaTodayResultView,
    MatkaMarketHistoryView,
    MatkaResultListView,
    MatkaConfigListView,
    MatkaUserBetListView,
    MatkaPlaceBetView,
    MatkaAdminMarketListCreateView,
    MatkaAdminMarketDetailView,
    MatkaAdminMarketStatusView,
    MatkaAdminDeclareResultView,
    MatkaAdminBetListView,
    MatkaAdminRateListView,
    MatkaAdminRateUpdateView,
    MatkaAdminSettlementListView,
    MatkaAdminSettlementVoidView,
    MatkaAdminHolidayListCreateView,
    MatkaAdminHolidayDeleteView,
    MatkaDeluxePublicStateView,
    MatkaDeluxeUserBetsView,
    MatkaDeluxePlaceBetView,
    MatkaDeluxeManageView,
    MatkaDeluxeDeclareView,
    MatkaDeluxeHistoryView,
)

app_name = 'matka'

urlpatterns = [
    # Deluxe Matka Unified Endpoints (User, Admin & Casino Manager)
    path('deluxe/', MatkaDeluxePublicStateView.as_view(), name='matka-deluxe-state'),
    path('deluxe/bets/', MatkaDeluxeUserBetsView.as_view(), name='matka-deluxe-user-bets'),
    path('deluxe/place-bet/', MatkaDeluxePlaceBetView.as_view(), name='matka-deluxe-place-bet'),
    path('deluxe/manage/', MatkaDeluxeManageView.as_view(), name='matka-deluxe-manage'),
    path('deluxe/declare/', MatkaDeluxeDeclareView.as_view(), name='matka-deluxe-declare'),
    path('deluxe/history/', MatkaDeluxeHistoryView.as_view(), name='matka-deluxe-history'),

    # User Portal Endpoints
    path('markets/', MatkaUserMarketListView.as_view(), name='matka-user-markets'),
    path('featured/', MatkaFeaturedMarketView.as_view(), name='matka-featured-market'),
    path('markets/<str:market_id>/today-result/', MatkaTodayResultView.as_view(), name='matka-market-today-result'),
    path('markets/<str:market_id>/history/', MatkaMarketHistoryView.as_view(), name='matka-market-history'),
    path('results/', MatkaResultListView.as_view(), name='matka-results'),
    path('configs/', MatkaConfigListView.as_view(), name='matka-configs'),
    path('bets/', MatkaUserBetListView.as_view(), name='matka-user-bets'),
    path('place-bet/', MatkaPlaceBetView.as_view(), name='matka-place-bet'),

    # Admin Portal Endpoints
    path('admin/markets/', MatkaAdminMarketListCreateView.as_view(), name='matka-admin-markets'),
    path('admin/markets/<str:market_id>/', MatkaAdminMarketDetailView.as_view(), name='matka-admin-market-detail'),
    path('admin/markets/<str:market_id>/status/', MatkaAdminMarketStatusView.as_view(), name='matka-admin-market-status'),
    path('admin/declare-result/', MatkaAdminDeclareResultView.as_view(), name='matka-admin-declare-result'),
    path('admin/bets/', MatkaAdminBetListView.as_view(), name='matka-admin-bets'),
    path('admin/rates/', MatkaAdminRateListView.as_view(), name='matka-admin-rates'),
    path('admin/rates/<str:game_type_id>/', MatkaAdminRateUpdateView.as_view(), name='matka-admin-rate-update'),
    path('admin/settlements/', MatkaAdminSettlementListView.as_view(), name='matka-admin-settlements'),
    path('admin/settlements/<str:settlement_id>/void/', MatkaAdminSettlementVoidView.as_view(), name='matka-admin-settlement-void'),
    path('admin/holidays/', MatkaAdminHolidayListCreateView.as_view(), name='matka-admin-holidays'),
    path('admin/holidays/<str:holiday_id>/', MatkaAdminHolidayDeleteView.as_view(), name='matka-admin-holiday-delete'),
]

