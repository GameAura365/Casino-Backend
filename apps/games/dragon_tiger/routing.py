"""
WebSocket URL routing for Dragon Tiger & Casino Manager live synchronization.
"""
from django.urls import re_path
from .consumers import DragonTigerConsumer

websocket_urlpatterns = [
    re_path(r'^ws/dragon-tiger/(?P<room_id>\d+)/$', DragonTigerConsumer.as_asgi()),
    re_path(r'^ws/casino-manager/live/$', DragonTigerConsumer.as_asgi()),
]

