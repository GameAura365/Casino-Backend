"""
WSGI config for Gaming Backend.
"""
import os
from django.core.wsgi import get_wsgi_application

# Production is the default for the deployed WSGI entrypoint. Local development
# must opt in explicitly with GAMING_ENV=development (or GAMING_SETTINGS_MODULE).
_default_settings = (
    'config.settings.development'
    if os.getenv('GAMING_ENV', '').strip().lower() in ('development', 'dev', 'local', 'test')
    else 'config.settings.production'
)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', os.getenv('GAMING_SETTINGS_MODULE', _default_settings))

application = get_wsgi_application()

