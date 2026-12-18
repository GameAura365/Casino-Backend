"""
API Version 1 (v1) Master URL Configuration.
Provides clean modular domain-oriented routing for all platform capabilities.
"""
from django.urls import include, path

from config.api_discovery import api_v1_index_view

app_name = 'v1'

urlpatterns = [
    path('', api_v1_index_view, name='v1-index'),
    # Identity, Authentication, and Agent Management
    path('users/', include('apps.users.urls', namespace='users')),

    # Wallet & Coin Ledger Management
    path('wallet/', include('apps.wallet.urls', namespace='wallet')),

    # Game Catalog & CMS Configurations
    path('games/', include('apps.games.urls', namespace='games')),

    # Dragon Tiger Casino Game
    path('dragon-tiger/', include('apps.games.dragon_tiger.urls', namespace='dragon-tiger')),

    # Andhra Bhar Casino Game
    path('andhra-bhar/', include('apps.games.andhra_bhar.urls', namespace='andhra-bhar')),

    # Lucky 7 Dice Game
    path('lucky-7/', include('apps.games.lucky_7.urls', namespace='lucky-7')),

    # Enterprise Teen Patti Game
    path('teenpatti/', include('apps.games.teenpatti.urls', namespace='teenpatti')),

    # Rummy Game
    path('rummy/', include('apps.games.rummy.urls', namespace='rummy')),

    # Match Rooms & Gameplay Sessions
    path('matches/', include('apps.matches.urls', namespace='matches')),

    # In-App Real-time Notifications
    path('notifications/', include('apps.notifications.urls', namespace='notifications')),
]

