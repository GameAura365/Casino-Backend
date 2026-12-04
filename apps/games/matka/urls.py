"""URL routing for Satta Matka."""
from django.urls import path
from apps.games.matka.views import (
    MatkaUserMarketListView,
    MatkaResultListView,
    MatkaConfigListView,
    MatkaUserBetListView,
    MatkaPlaceBetView,
    MatkaAdminMarketListCreateView,
    MatkaAdminMarketStatusView,
    MatkaAdminDeclareResultView,
    MatkaAdminBetListView,
    MatkaAdminRateListView,
    MatkaAdminRateUpdateView,
    MatkaAdminSettlementListView,
    MatkaAdminSettlementVoidView,
    MatkaAdminHolidayListCreateView,
    MatkaAdminHolidayDeleteView,
)

app_name = 'matka'

urlpatterns = [
    # User Portal Endpoints
    path('markets/', MatkaUserMarketListView.as_view(), name='matka-user-markets'),
    path('results/', MatkaResultListView.as_view(), name='matka-results'),
    path('configs/', MatkaConfigListView.as_view(), name='matka-configs'),
    path('bets/', MatkaUserBetListView.as_view(), name='matka-user-bets'),
    path('place-bet/', MatkaPlaceBetView.as_view(), name='matka-place-bet'),

    # Admin Portal Endpoints
    path('admin/markets/', MatkaAdminMarketListCreateView.as_view(), name='matka-admin-markets'),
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

