"""
URL routing configuration for the Games app.
Provides Public Game Catalog endpoints, Banner endpoints, and Admin Configuration endpoints.
"""
from django.urls import path
from apps.games.views import (
    PublicGameListView,
    PublicGameDetailView,
    AdminGameListCreateView,
    AdminGameDetailView,
    AdminGameToggleStatusView,
    PublicHeroBannersView,
    AdminBannerListCreateView,
    AdminBannerDetailView,
)

app_name = 'games'

urlpatterns = [
    # Public Player Catalog
    path('', PublicGameListView.as_view(), name='game-list'),
    path('public/', PublicGameListView.as_view(), name='game-public-list'),
    path('public/<str:game_id_or_slug>/', PublicGameDetailView.as_view(), name='game-public-detail'),

    # CMS Hero Banners
    path('banners/hero/', PublicHeroBannersView.as_view(), name='public-hero-banners'),
    path('admin/banners/', AdminBannerListCreateView.as_view(), name='admin-banners-list'),
    path('admin/banners/<str:slot_id>/', AdminBannerDetailView.as_view(), name='admin-banner-detail'),

    # Admin Game Management & Operations
    path('admin/', AdminGameListCreateView.as_view(), name='admin-game-list-create'),
    path('admin/<str:game_id_or_slug>/', AdminGameDetailView.as_view(), name='admin-game-detail'),
    path('admin/<str:game_id_or_slug>/toggle-status/', AdminGameToggleStatusView.as_view(), name='admin-game-toggle-status'),

    # Detail view
    path('<str:game_id_or_slug>/', PublicGameDetailView.as_view(), name='game-detail'),
]
