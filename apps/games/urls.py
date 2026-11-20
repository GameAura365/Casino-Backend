"""
URL routing configuration for the Games app.
Provides Public Game Catalog endpoints and Admin Configuration endpoints.
"""
from django.urls import path
from .views import (
    PublicGameListView,
    PublicGameDetailView,
    AdminGameListCreateView,
    AdminGameDetailView,
    AdminGameConfigureEntryLimitsView,
    AdminGameConfigureRulesView,
    AdminGameToggleStatusView,
)

app_name = 'games'

urlpatterns = [
    # 5. Public / Player Lobby Game Listing
    path('', PublicGameListView.as_view(), name='game-list'),
    path('public/', PublicGameListView.as_view(), name='game-public-list'),
    path('public/<str:game_id_or_slug>/', PublicGameDetailView.as_view(), name='game-public-detail'),

    # ========================================================================
    # Admin Game Management & Configuration Endpoints (Strictly IsAdminRole)
    # ========================================================================
    # 5. View all games (Admin) & Create game
    path('admin/', AdminGameListCreateView.as_view(), name='admin-game-list-create'),

    # 1. Select game / Update / Delete game
    path('admin/<str:game_id_or_slug>/', AdminGameDetailView.as_view(), name='admin-game-detail'),

    # 6. Configure game entry coin limits
    path('admin/<str:game_id_or_slug>/entry-limits/', AdminGameConfigureEntryLimitsView.as_view(), name='admin-game-configure-entry-limits'),

    # 7. Configure game rules and supported player counts
    path('admin/<str:game_id_or_slug>/rules/', AdminGameConfigureRulesView.as_view(), name='admin-game-configure-rules'),

    # Toggle operational status (ACTIVE, MAINTENANCE, INACTIVE)
    path('admin/<str:game_id_or_slug>/toggle-status/', AdminGameToggleStatusView.as_view(), name='admin-game-toggle-status'),

    # Direct Convenience Endpoints
    path('<str:game_id_or_slug>/entry-limits/', AdminGameConfigureEntryLimitsView.as_view(), name='game-configure-entry-limits'),
    path('<str:game_id_or_slug>/rules/', AdminGameConfigureRulesView.as_view(), name='game-configure-rules'),
    path('<str:game_id_or_slug>/toggle-status/', AdminGameToggleStatusView.as_view(), name='game-toggle-status'),

    # 1. Select game (Public / Player View)
    path('<str:game_id_or_slug>/', PublicGameDetailView.as_view(), name='game-detail'),
]
