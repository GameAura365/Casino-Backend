"""
Matches Django Admin Registration.
"""
from django.contrib import admin
from apps.matches.models import GameRoom, Room, RoomPlayer, GameSession, GameResult

try:
    if not admin.site.is_registered(GameRoom):
        admin.site.register(GameRoom)
except Exception:
    pass

try:
    if not admin.site.is_registered(GameSession):
        admin.site.register(GameSession)
except Exception:
    pass

