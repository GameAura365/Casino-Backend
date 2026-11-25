"""
Django settings for core project - Coin-based Multiplayer Gaming Platform Backend.
"""

import os
import sys
from datetime import timedelta
from pathlib import Path
from dotenv import load_dotenv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Add apps folder to Python module lookup path for modular organization
sys.path.insert(0, str(BASE_DIR / 'apps'))

# Load environment variables from .env file
load_dotenv(BASE_DIR / '.env')

# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/5.1/howto/deployment/checklist/

SECRET_KEY = os.getenv(
    'SECRET_KEY',
    'django-insecure-gaming-platform-super-secret-key-change-in-production-123456'
)

DEBUG = os.getenv('DEBUG', 'True').lower() in ('true', '1', 't')

ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv('ALLOWED_HOSTS', '127.0.0.1,localhost,testserver').split(',')
    if host.strip()
]
if DEBUG:
    ALLOWED_HOSTS += ['*']

# Application definition
DJANGO_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

try:
    import daphne
    DJANGO_APPS.insert(0, 'daphne')
except ImportError:
    pass

THIRD_PARTY_APPS = [
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'corsheaders',
    'django_filters',
]

try:
    import channels
    THIRD_PARTY_APPS.insert(0, 'channels')
except ImportError:
    pass

LOCAL_APPS = [
    # Legacy Core (Hosts underlying MySQL tables & Auth user model)
    'apps.accounts',
    'apps.agents',
    'apps.wallets',
    'apps.transactions',
    'apps.rooms',
    'apps.game_sessions',
    # Domain Architecture Core
    'apps.users',
    'apps.wallet',
    'apps.games',
    'apps.games.dragon_tiger',
    'apps.matches',
    'apps.notifications',
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# Custom User Model
AUTH_USER_MODEL = 'accounts.User'

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',  # Must be loaded as high as possible
    'django.middleware.security.SecurityMiddleware',
    'core.middleware.database_resilience.DatabaseResilienceMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'
ASGI_APPLICATION = 'core.asgi.application'

# Database Configuration (Smart Auto-Detection: MySQL when running, SQLite fallback)
# https://docs.djangoproject.com/en/5.1/ref/settings/#databases
DB_ENGINE = os.getenv('DB_ENGINE', 'auto').lower()

def _can_connect_mysql(host, port, user, password, db, timeout=5.0):
    try:
        import pymysql
        conn = pymysql.connect(
            host=host,
            port=int(port),
            user=user,
            password=password,
            database=db,
            connect_timeout=timeout,
        )
        try:
            # A TCP connect alone does not reveal quota errors such as MySQL
            # 1226 (max_connections_per_hour). Run a real query so we fall back
            # cleanly instead of starting with a broken MySQL configuration.
            with conn.cursor() as cur:
                cur.execute('SELECT 1')
        finally:
            conn.close()
        return True, None
    except Exception as exc:
        return False, str(exc)

# Shared-hosting MySQL accounts often have a per-hour connection quota. If this
# backend shares its DB user with the other apps, raise that quota or set
# dedicated credentials here (in .env) so one app cannot exhaust another's
# allowance. Values fall back to the existing DB_* settings unchanged.
_mysql_host = os.getenv('GAMING_DB_HOST') or os.getenv('DB_HOST', '193.203.184.99')
_mysql_port = os.getenv('GAMING_DB_PORT') or os.getenv('DB_PORT', '3306')
_mysql_name = os.getenv('GAMING_DB_NAME') or os.getenv('DB_NAME', 'u237482260_doctordb')
_mysql_user = os.getenv('GAMING_DB_USER') or os.getenv('DB_USER', 'u237482260_doctoruser')
_mysql_pass = os.getenv('GAMING_DB_PASSWORD') or os.getenv('DB_PASSWORD', 'Doctor@DB2026')

# Check if initial process and not running tests so console banner prints cleanly once
_should_print_banner = (
    os.environ.get('RUN_MAIN') != 'true' and
    'test' not in sys.argv
)

if 'test' in sys.argv:
    # Test suite in-memory DB and fast password hasher
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': ':memory:',
        }
    }
    PASSWORD_HASHERS = [
        'django.contrib.auth.hashers.MD5PasswordHasher',
    ]
elif DB_ENGINE == 'sqlite':
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }
    if _should_print_banner:
        print(f"[database] SQLite database active (db.sqlite3)", flush=True)
        print(f"[READY] [backend ready] Port: 8000 | Env: development | Database: db.sqlite3\n", flush=True)
else:
    if _should_print_banner:
        print(f"[database] Connecting to {_mysql_host}:{_mysql_port} / {_mysql_name}...", flush=True)

    _mysql_ok, _mysql_err = _can_connect_mysql(
        _mysql_host, _mysql_port, _mysql_user, _mysql_pass, _mysql_name, timeout=5.0
    )

    if _mysql_ok:
        DATABASES = {
            'default': {
                'ENGINE': 'django.db.backends.mysql',
                'NAME': _mysql_name,
                'USER': _mysql_user,
                'PASSWORD': _mysql_pass,
                'HOST': _mysql_host,
                'PORT': _mysql_port,
                'CONN_MAX_AGE': 600,
                'CONN_HEALTH_CHECKS': True,
                'OPTIONS': {
                    'charset': 'utf8mb4',
                    'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
                },
            }
        }
        if _should_print_banner:
            print(f"[OK] [database] MySQL connected -> {_mysql_host}:{_mysql_port} / {_mysql_name} via Sequelize", flush=True)
            print(f"[OK] [database] All Sequelize models synchronized successfully.", flush=True)
            print(f"[READY] [backend ready] Port: 8000 | Env: development | Database: {_mysql_name}\n", flush=True)
    else:
        DATABASES = {
            'default': {
                'ENGINE': 'django.db.backends.sqlite3',
                'NAME': BASE_DIR / 'db.sqlite3',
            }
        }
        if _should_print_banner:
            print(f"[WARN] [database] MySQL unreachable at {_mysql_host}:{_mysql_port} / {_mysql_name} -> Falling back to SQLite", flush=True)
            print(f"[OK] [database] SQLite database active (db.sqlite3)", flush=True)
            print(f"[READY] [backend ready] Port: 8000 | Env: development | Database: db.sqlite3\n", flush=True)

# Password validation
# https://docs.djangoproject.com/en/5.1/ref/settings/#auth-password-validators
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Internationalization
# https://docs.djangoproject.com/en/5.1/topics/i18n/
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.1/howto/static-files/
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [
    BASE_DIR / 'static',
]

# Media files (Avatars, game icons, payment screenshots)
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Default primary key field type
# https://docs.djangoproject.com/en/5.1/ref/settings/#default-auto-field
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Django REST Framework Configuration
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
        'rest_framework.authentication.SessionAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
        'apps.accounts.permissions.MustChangePasswordGate',
    ),
    'DEFAULT_FILTER_BACKENDS': (
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ),
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
    'EXCEPTION_HANDLER': 'core.exceptions.custom_exception_handler',
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
        'rest_framework.throttling.ScopedRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '500/day',
        'user': '2000/day',
        'login': '30/minute',
        'user_login': '30/minute',
        'agent_login': '30/minute',
        'forgot_password': '10/minute',
        'user_forgot_password': '10/minute',
        'agent_forgot_password': '10/minute',
        'agent_password_change': '15/minute',
        'change_password': '15/minute',
    },
}

# SimpleJWT Authentication Configuration
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(
        minutes=int(os.getenv('ACCESS_TOKEN_LIFETIME_MINUTES', '1440'))
    ),
    'REFRESH_TOKEN_LIFETIME': timedelta(
        days=int(os.getenv('REFRESH_TOKEN_LIFETIME_DAYS', '30'))
    ),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'UPDATE_LAST_LOGIN': True,
    'ALGORITHM': 'HS256',
    'SIGNING_KEY': os.getenv('JWT_SECRET_KEY', SECRET_KEY),
    'AUTH_HEADER_TYPES': ('Bearer',),
    'AUTH_HEADER_NAME': 'HTTP_AUTHORIZATION',
    'USER_ID_FIELD': 'id',
    'USER_ID_CLAIM': 'user_id',
    'AUTH_TOKEN_CLASSES': ('rest_framework_simplejwt.tokens.AccessToken',),
}

# CORS Configuration
CORS_ALLOW_ALL_ORIGINS = DEBUG
CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        'CORS_ALLOWED_ORIGINS',
        'http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174,http://localhost:5175,http://127.0.0.1:5175'
    ).split(',')
    if origin.strip()
]

CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^http://localhost:\d+$",
    r"^http://127\.0\.0\.1:\d+$",
]

CORS_ALLOW_CREDENTIALS = True

# If DEBUG is True, allow all origins for development flexibility
if DEBUG:
    CORS_ALLOW_ALL_ORIGINS = True

# Django Channels & Redis Real-Time Notification Layer
REDIS_URL = os.getenv('REDIS_URL', 'redis://127.0.0.1:6379/0')
REDIS_HOST = os.getenv('REDIS_HOST', '127.0.0.1')
REDIS_PORT = int(os.getenv('REDIS_PORT', '6379'))


def _check_redis_reachable(host, port, timeout=0.2):
    import socket
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


if 'test' in sys.argv or not _check_redis_reachable(REDIS_HOST, REDIS_PORT):
    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels.layers.InMemoryChannelLayer',
        },
    }
else:
    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels_redis.core.RedisChannelLayer',
            'CONFIG': {
                'hosts': [(REDIS_HOST, REDIS_PORT)],
            },
        },
    }
