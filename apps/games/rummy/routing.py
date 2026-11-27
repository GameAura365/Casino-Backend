"""
WebSocket URL Routing for Real Money Rummy.
"""
from django.urls import re_path
from .consumers import RummyConsumer

websocket_urlpatterns = [
    re_path(r'^ws/rummy/room/(?P<room_id>[\w-]+)/$', RummyConsumer.as_asgi()),
    re_path(r'^ws/rummy/game/(?P<game_id>[\w-]+)/$', RummyConsumer.as_asgi()),
]

