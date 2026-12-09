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
    for host in os.getenv('ALLOWED_HOSTS', '127.0.0.1,localhost,testserver').split(',')
    if host.strip()
]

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

# Database Configuration: dedicated local MySQL instance only.
# Credentials come from GAMING_DB_* in .env; doctor-platform DB_* values are ignored.
DB_HOST = os.getenv('GAMING_DB_HOST', '127.0.0.1')
DB_PORT = os.getenv('GAMING_DB_PORT', '3307')
DB_NAME = os.getenv('GAMING_DB_NAME', 'gaming_db')
DB_USER = os.getenv('GAMING_DB_USER', 'gaming_user')
DB_PASSWORD = os.getenv('GAMING_DB_PASSWORD', '')

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': DB_NAME,
        'USER': DB_USER,
        'PASSWORD': DB_PASSWORD,
        'HOST': DB_HOST,
        'PORT': DB_PORT,
        'CONN_MAX_AGE': 240,
        'CONN_HEALTH_CHECKS': True,
        'OPTIONS': {'charset': 'utf8mb4'},
        'TEST': {'CHARSET': 'utf8mb4', 'COLLATION': 'utf8mb4_unicode_ci'},
    }
}

def _check_mysql_connection(host, port, user, password, db_name, timeout=3.0):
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
        return False, str(exc)


if 'test' in sys.argv:
    PASSWORD_HASHERS = [
        'django.contrib.auth.hashers.MD5PasswordHasher',
    ]
elif (
    os.environ.get('RUN_MAIN') != 'true'
    and os.getenv('GAMING_DB_STARTUP_PROBE', '0').strip().lower() in ('1', 'true', 'yes', 'on')
):
    _db_ok, _db_err = _check_mysql_connection(DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME)
    if _db_ok:
        print(f"[database] MySQL connection SUCCESS ({DB_HOST}:{DB_PORT} / {DB_NAME})", flush=True)
    else:
        print(f"[database] MySQL connection FAILED ({DB_HOST}:{DB_PORT} / {DB_NAME}): {_db_err}", flush=True)
        if DB_HOST in ('127.0.0.1', 'localhost'):
            print(
                "[database] Hint: Start local MySQL with: "
                "C:\\mydoctor\\mysql\\bin\\mysqld.exe --defaults-file=C:\\gaming\\mysql-gaming.ini",
                flush=True,
            )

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

CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^http://localhost:\d+$",
    r"^http://127\.0\.0\.1:\d+$",
]
CORS_ALLOW_CREDENTIALS = True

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
    },
}

