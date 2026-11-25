"""
Andhra Bhar Channels WebSocket Routing.
"""
from django.urls import re_path
from .consumers import AndhraBharConsumer

websocket_urlpatterns = [
    re_path(r'^ws/andhra-bhar/(?P<game_id>[\w-]+)/$', AndhraBharConsumer.as_asgi()),
    re_path(r'^ws/game/(?P<game_id>[\w-]+)/$', AndhraBharConsumer.as_asgi()),
]

