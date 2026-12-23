"""
Base Settings for Gaming Backend Modular Monolith.
Shared configuration inherited by development, staging, and production environments.
"""
import os
import secrets
import sys
from datetime import timedelta
from pathlib import Path
from dotenv import load_dotenv

# Build paths inside the project: BASE_DIR is c:\gaming\backendgaming
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Add root and apps folders to Python module lookup path
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
if str(BASE_DIR / 'apps') not in sys.path:
    sys.path.insert(0, str(BASE_DIR / 'apps'))

# Load environment variables from .env
load_dotenv(BASE_DIR / '.env')

# No hardcoded fallback: production must supply SECRET_KEY. When absent (local
# development/test only), use a per-process ephemeral key; it is never logged.
SECRET_KEY = os.getenv('SECRET_KEY') or secrets.token_urlsafe(64)

DEBUG = False

ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv(
        'ALLOWED_HOSTS',
        '127.0.0.1,localhost,testserver,casino-backend-production-8058df32.up.railway.app'
    ).split(',')
    if host.strip()
]

# The deployed Railway backend host must be accepted even when ALLOWED_HOSTS is
# overridden by the platform environment.
RAILWAY_BACKEND_HOST = 'casino-backend-production-8058df32.up.railway.app'
if RAILWAY_BACKEND_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RAILWAY_BACKEND_HOST)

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

# Domain-Oriented Modular Applications
LOCAL_APPS = [
    # Legacy Core (accounts/auth domain models on local SQLite)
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
    'apps.games.andhra_bhar',
    'apps.games.lucky_7',
    'apps.games.matka',
    'apps.games.teenpatti',
    'apps.games.rummy',
    'apps.matches',
    'apps.sports',
    'apps.notifications',
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# Custom User Model
AUTH_USER_MODEL = 'accounts.User'

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'core.middleware.RequestLoggingMiddleware',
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

WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

# Database Configuration: Hostinger MySQL / MariaDB, Railway MySQL, or local MySQL.
# Supports GAMING_DB_*, DB_*, and Railway's MYSQL* environment variables.
DB_HOST = (
    os.getenv('GAMING_DB_HOST')
    or os.getenv('DB_HOST')
    or os.getenv('MYSQLHOST')
    or os.getenv('MYSQL_HOST')
    or '127.0.0.1'
)
DB_PORT = (
    os.getenv('GAMING_DB_PORT')
    or os.getenv('DB_PORT')
    or os.getenv('MYSQLPORT')
    or os.getenv('MYSQL_PORT')
    or '3306'
)
DB_NAME = (
    os.getenv('GAMING_DB_NAME')
    or os.getenv('DB_NAME')
    or os.getenv('MYSQLDATABASE')
    or os.getenv('MYSQL_DATABASE')
    or 'gaming_db'
)
DB_USER = (
    os.getenv('GAMING_DB_USER')
    or os.getenv('DB_USER')
    or os.getenv('MYSQLUSER')
    or os.getenv('MYSQL_USER')
    or 'gaming_user'
)
DB_PASSWORD = (
    os.getenv('GAMING_DB_PASSWORD')
    or os.getenv('DB_PASSWORD')
    or os.getenv('MYSQLPASSWORD')
    or os.getenv('MYSQL_PASSWORD')
    or os.getenv('MYSQL_ROOT_PASSWORD')
    or ''
)

# With core.db_pool active, CONN_MAX_AGE=0 returns connections to the shared pool
# after each request so 5-10 pooled MySQL connections serve all threads safely.
DB_CONN_MAX_AGE = int(os.getenv('DB_CONN_MAX_AGE', '0'))

_db_options = {
    'charset': 'utf8mb4',
    'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
    'connect_timeout': int(os.getenv('DB_CONNECT_TIMEOUT', '10')),
    'read_timeout': int(os.getenv('DB_READ_TIMEOUT', '30')),
    'write_timeout': int(os.getenv('DB_WRITE_TIMEOUT', '30')),
}
_db_ssl_ca = os.getenv('DB_SSL_CA', '').strip()
if _db_ssl_ca:
    _db_options['ssl'] = {'ca': _db_ssl_ca}

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': DB_NAME,
        'USER': DB_USER,
        'PASSWORD': DB_PASSWORD,
        'HOST': DB_HOST,
        'PORT': DB_PORT,
        'CONN_MAX_AGE': DB_CONN_MAX_AGE,
        'CONN_HEALTH_CHECKS': True,
        'OPTIONS': _db_options,
        'TEST': {'CHARSET': 'utf8mb4', 'COLLATION': 'utf8mb4_unicode_ci'},
    }
}

def _check_mysql_connection(host, port, user, password, db_name, timeout=5.0):
    """Probe MySQL connectivity for clear startup console diagnostics."""
    try:
        import pymysql
        conn = pymysql.connect(
            host=host,
            port=int(port),
            user=user,
            password=password,
            database=db_name,
            connect_timeout=timeout,
        )
        conn.close()
        return True, None
    except Exception as exc:
        code = exc.args[0] if getattr(exc, 'args', None) else None
        if code == 1226:
            return False, "OperationalError(1226: max_connections_per_hour limit reached)"
        return False, f"{type(exc).__name__}({code})" if code else type(exc).__name__


if 'test' in sys.argv:
    PASSWORD_HASHERS = [
        'django.contrib.auth.hashers.MD5PasswordHasher',
    ]
elif (
    os.environ.get('RUN_MAIN') != 'true'
    and os.getenv('GAMING_DB_STARTUP_PROBE', '1').strip().lower() in ('1', 'true', 'yes', 'on')
):
    _db_ok, _db_err = _check_mysql_connection(DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME)
    if _db_ok:
        print(f"[database] MySQL connection SUCCESS ({DB_HOST}:{DB_PORT}/{DB_NAME})", flush=True)
    else:
        print(f"[database] MySQL connection FAILED ({DB_HOST}:{DB_PORT}/{DB_NAME}): {_db_err}", flush=True)

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static'] if (BASE_DIR / 'static').exists() else []

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Upload guardrails (payment receipts, profile images). The web server / object
# storage should enforce the same limits; see docs/operations.md.
DATA_UPLOAD_MAX_MEMORY_SIZE = int(os.getenv('DATA_UPLOAD_MAX_MEMORY_SIZE', str(5 * 1024 * 1024)))
FILE_UPLOAD_MAX_MEMORY_SIZE = int(os.getenv('FILE_UPLOAD_MAX_MEMORY_SIZE', str(5 * 1024 * 1024)))

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Django REST Framework Configuration
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
        'rest_framework.authentication.SessionAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
        'core.permissions.MustChangePasswordGate',
    ),
    'DEFAULT_FILTER_BACKENDS': (
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ),
    'DEFAULT_PAGINATION_CLASS': 'core.pagination.StandardPagination',
    'PAGE_SIZE': 20,
    'EXCEPTION_HANDLER': 'core.exceptions.custom_exception_handler',
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
        'rest_framework.throttling.ScopedRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '100000/day',
        'user': '200000/day',
        'wallet_balance': '120/minute',
        'login': '30/minute',
        'user_login': '30/minute',
        'agent_login': '30/minute',
        'forgot_password': '10/minute',
        'user_forgot_password': '10/minute',
        'agent_forgot_password': '10/minute',
        'agent_password_change': '15/minute',
        'change_password': '15/minute',
        'sports_events': '120/minute',
        'sports_stream': '60/minute',
    },
}

SIMPLE_JWT = {
    # Short-lived access tokens; panels refresh quietly in the background.
    # Override in `.env` when a different posture is required.
    'ACCESS_TOKEN_LIFETIME': timedelta(
        minutes=int(os.getenv('ACCESS_TOKEN_LIFETIME_MINUTES', '60'))
    ),
    'REFRESH_TOKEN_LIFETIME': timedelta(
        days=int(os.getenv('REFRESH_TOKEN_LIFETIME_DAYS', '7'))
    ),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'UPDATE_LAST_LOGIN': True,
    'ALGORITHM': 'HS256',
    'SIGNING_KEY': os.getenv('JWT_SECRET_KEY') or SECRET_KEY,
    'AUTH_HEADER_TYPES': ('Bearer',),
    'AUTH_HEADER_NAME': 'HTTP_AUTHORIZATION',
    'USER_ID_FIELD': 'id',
    'USER_ID_CLAIM': 'user_id',
    'AUTH_TOKEN_CLASSES': ('rest_framework_simplejwt.tokens.AccessToken',),
}

CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        'CORS_ALLOWED_ORIGINS',
        'http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174,http://localhost:5175,http://127.0.0.1:5175'
    ).split(',')
    if origin.strip()
]
# The Railway deployment origin is permitted as well, even when the platform
# overrides CORS_ALLOWED_ORIGINS via the environment.
_RAILWAY_BACKEND_ORIGIN = f'https://{RAILWAY_BACKEND_HOST}'
if _RAILWAY_BACKEND_ORIGIN not in CORS_ALLOWED_ORIGINS:
    CORS_ALLOWED_ORIGINS.append(_RAILWAY_BACKEND_ORIGIN)

CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https://.*\.up\.railway\.app$",
    r"^https://.*\.vercel\.app$",
    r"^https://.*\.netlify\.app$",
    r"^http://localhost:\d+$",
    r"^http://127\.0\.0\.1:\d+$",
]
CORS_ALLOW_CREDENTIALS = True

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv('CSRF_TRUSTED_ORIGINS', '').split(',')
    if origin.strip()
]
for _trusted_origin in (
    _RAILWAY_BACKEND_ORIGIN,
    'https://*.up.railway.app',
    'https://*.vercel.app',
    'https://*.netlify.app',
    'http://localhost:*',
    'http://127.0.0.1:*',
):
    if _trusted_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_trusted_origin)

# Redis / Channel Layer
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

# Console logging for the shared game-result controller so the 10-round
# Bot/User cycle is visible in the server console and log files.
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'game_pattern': {
            'format': '[%(asctime)s] %(levelname)s %(name)s: %(message)s',
        },
    },
    'handlers': {
        'game_pattern_console': {
            'class': 'logging.StreamHandler',
            'formatter': 'game_pattern',
        },
    },
    'loggers': {
        'core.request': {
            'handlers': ['game_pattern_console'],
            'level': os.getenv('API_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
        'core.database': {
            'handlers': ['game_pattern_console'],
            'level': os.getenv('DB_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
        'apps.games': {
            'handlers': ['game_pattern_console'],
            'level': os.getenv('GAME_PATTERN_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
        'apps.wallets': {
            'handlers': ['game_pattern_console'],
            'level': os.getenv('WALLET_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
        'apps.games.services.result_control_service': {
            'handlers': ['game_pattern_console'],
            'level': os.getenv('GAME_PATTERN_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
        'apps.sports': {
            'handlers': ['game_pattern_console'],
            'level': os.getenv('SPORTS_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
    },
}

# Cricket Database REST API (https://cricketdatabase.com/ - Cricket optional supplement)
CRICKET_DATABASE_API_BASE_URL = os.getenv(
    'CRICKET_DATABASE_API_BASE_URL',
    'https://api.cricketdatabase.com/v1',
).strip().rstrip('/')
CRICKET_DATABASE_API_KEY = os.getenv('CRICKET_DATABASE_API_KEY', '').strip()
CRICKET_DATABASE_TIMEOUT_SECONDS = max(3, int(os.getenv('CRICKET_DATABASE_TIMEOUT_SECONDS', '10')))
CRICKET_DATABASE_CACHE_SECONDS = max(30, int(os.getenv('CRICKET_DATABASE_CACHE_SECONDS', '180')))

# Betfair Vendor Sports & Racing API (https://vendorapi.tresting.com/v3/)
BETFAIR_VENDOR_ENABLED = os.getenv('BETFAIR_VENDOR_ENABLED', 'True').strip().lower() in ('1', 'true', 'yes', 'on')
BETFAIR_VENDOR_API_BASE_URL = os.getenv(
    'BETFAIR_VENDOR_API_BASE_URL',
    'https://vendorapi.tresting.com/v3',
).strip().rstrip('/')
BETFAIR_VENDOR_API_TOKEN = os.getenv('BETFAIR_VENDOR_API_TOKEN', '').strip()
BETFAIR_VENDOR_TIMEOUT_SECONDS = max(3, int(os.getenv('BETFAIR_VENDOR_TIMEOUT_SECONDS', '10')))
BETFAIR_VENDOR_CACHE_SECONDS = max(5, int(os.getenv('BETFAIR_VENDOR_CACHE_SECONDS', '60')))
BETFAIR_VENDOR_ODDS_CACHE_SECONDS = max(2, int(os.getenv('BETFAIR_VENDOR_ODDS_CACHE_SECONDS', '10')))
BETFAIR_VENDOR_FORCE_IPV4 = os.getenv('BETFAIR_VENDOR_FORCE_IPV4', 'True').strip().lower() in ('1', 'true', 'yes', 'on')
SPORTS_CRICKET_PROVIDER = os.getenv('SPORTS_CRICKET_PROVIDER', 'betfair_vendor').strip().lower()

# Live Video Streaming Integration (https://tv.tvscore.live/)
SPORTS_STREAMING_ENABLED = os.getenv('SPORTS_STREAMING_ENABLED', 'True').strip().lower() in ('1', 'true', 'yes', 'on')
SPORTS_STREAMING_PROVIDER = os.getenv('SPORTS_STREAMING_PROVIDER', 'tvscore').strip().lower()
SPORTS_STREAMING_BASE_URL = os.getenv(
    'SPORTS_STREAMING_BASE_URL',
    'https://tv.tvscore.live',
).strip().rstrip('/')
SPORTS_STREAMING_TOKEN_TTL_SECONDS = max(60, int(os.getenv('SPORTS_STREAMING_TOKEN_TTL_SECONDS', '1800')))
SPORTS_STREAMING_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv('SPORTS_STREAMING_ALLOWED_ORIGINS', 'https://aura365.org').split(',')
    if origin.strip()
]




