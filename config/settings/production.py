"""
Production Environment Settings.
"""
from .base import *

DEBUG = False

CORS_ALLOW_ALL_ORIGINS = False

# Production Security Headers
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

