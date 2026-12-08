"""
Test settings: run the suite against a local MySQL instance without touching
the shared production database or the project `.env` credentials.

Usage:
    $env:RUN_MAIN='true'
    python manage.py test --settings=config.settings.test --noinput

Override the database with GAMING_TEST_DB_* (or GAMING_DB_*) when needed.
"""
import os

from .base import *  # noqa: F401,F403

DATABASES['default'].update({
    'ENGINE': 'django.db.backends.mysql',
    'NAME': os.getenv('GAMING_TEST_DB_NAME', 'gaming_db'),
    'USER': os.getenv('GAMING_TEST_DB_USER', 'root'),
    'PASSWORD': os.getenv('GAMING_TEST_DB_PASSWORD', ''),
    'HOST': os.getenv('GAMING_TEST_DB_HOST', '127.0.0.1'),
    'PORT': os.getenv('GAMING_TEST_DB_PORT', '3307'),
    'CONN_MAX_AGE': 0,
    'CONN_HEALTH_CHECKS': False,
    'OPTIONS': {'charset': 'utf8mb4'},
    'TEST': {'CHARSET': 'utf8mb4', 'COLLATION': 'utf8mb4_unicode_ci'},
})

PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']

# Tests are run over plain HTTP locally.
SECURE_SSL_REDIRECT = False
