"""
API Version 1 (v1) Master URL Configuration.
Provides clean modular domain-oriented routing for all platform capabilities.
"""
from django.urls import include, path

app_name = 'v1'

urlpatterns = [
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

    # External Live Sports APIs disabled (uncomment to re-enable):
    # path('cricket/', include('apps.cricket.urls', namespace='cricket-v1')),
    # path('football/', include('apps.football.urls', namespace='football-v1')),
    # path('tennis/', include('apps.tennis.urls', namespace='tennis-v1')),

    # In-App Real-time Notifications
    path('notifications/', include('apps.notifications.urls', namespace='notifications')),
]

