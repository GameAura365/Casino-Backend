"""
ASGI configuration for core project - Coin-based Multiplayer Gaming Platform Backend.
Routes HTTP requests to standard Django ASGI handler and WebSockets to Django Channels with JWT authentication.
"""
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'core.settings')
django.setup()

from django.core.asgi import get_asgi_application
from channels.routing import ProtocolTypeRouter, URLRouter
from apps.notifications.middleware import JWTAuthMiddlewareStack
import apps.notifications.routing

django_http_app = get_asgi_application()

application = ProtocolTypeRouter({
    "http": django_http_app,
    "websocket": JWTAuthMiddlewareStack(
        URLRouter(
            apps.notifications.routing.websocket_urlpatterns
        )
    ),
})
