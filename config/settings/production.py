"""
Production Environment Settings.

Fails fast when security-critical secrets are missing or still set to the
insecure placeholders shipped in `.env.example`. Copying the example file
verbatim will NOT boot in production; generate real keys first.
"""
import os

from django.core.exceptions import ImproperlyConfigured

from .base import *

DEBUG = False

CORS_ALLOW_ALL_ORIGINS = False


def _require_strong_secret(env_name: str, *, min_length: int = 32) -> str:
    value = (os.getenv(env_name) or '').strip()
    lowered = value.lower()
    if not value:
        raise ImproperlyConfigured(
            f"{env_name} must be set to a unique, random value in production."
        )
    if 'insecure' in lowered or 'change-in-production' in lowered or 'change_me' in lowered:
        raise ImproperlyConfigured(
            f"{env_name} is still using an example/placeholder value. Generate a real secret."
        )
    if len(value) < min_length:
        raise ImproperlyConfigured(
            f"{env_name} must be at least {min_length} characters long."
        )
    return value


SECRET_KEY = _require_strong_secret('SECRET_KEY')
JWT_SECRET_KEY = _require_strong_secret('JWT_SECRET_KEY')
SIMPLE_JWT['SIGNING_KEY'] = JWT_SECRET_KEY

# A wildcard host disables Host-header validation and enables cache-poisoning.
if '*' in ALLOWED_HOSTS:
    raise ImproperlyConfigured(
        "ALLOWED_HOSTS must list explicit production hostnames; '*' is not allowed."
    )

# Production Security Headers
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True

# Honour the TLS-terminating reverse proxy when deployed behind one.
if os.getenv('GAMING_BEHIND_TLS_PROXY', 'True').strip().lower() in ('1', 'true', 'yes', 'on'):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

