"""
ASGI config for Gaming Backend.
Routes HTTP requests to standard Django ASGI handler and WebSockets to Django Channels with JWT authentication.
"""
import os
import django

# Production is the default for the deployed ASGI entrypoint. Local development
# must opt in explicitly with GAMING_ENV=development (or GAMING_SETTINGS_MODULE).
_default_settings = (
    'config.settings.development'
    if os.getenv('GAMING_ENV', '').strip().lower() in ('development', 'dev', 'local', 'test')
    else 'config.settings.production'
)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', os.getenv('GAMING_SETTINGS_MODULE', _default_settings))
django.setup()

from django.core.asgi import get_asgi_application
from channels.routing import ProtocolTypeRouter, URLRouter
from apps.notifications.middleware import JWTAuthMiddlewareStack
import apps.notifications.routing
import apps.games.andhra_bhar.routing
import apps.games.dragon_tiger.routing
import apps.games.rummy.routing

django_http_app = get_asgi_application()

all_websocket_routes = (
    apps.notifications.routing.websocket_urlpatterns +
    apps.games.andhra_bhar.routing.websocket_urlpatterns +
    apps.games.dragon_tiger.routing.websocket_urlpatterns +
    apps.games.rummy.routing.websocket_urlpatterns
)

application = ProtocolTypeRouter({
    "http": django_http_app,
    "websocket": JWTAuthMiddlewareStack(
        URLRouter(
            all_websocket_routes
        )
    ),
})

