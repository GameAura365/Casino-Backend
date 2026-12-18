"""Production-style WSGI server for the gaming backend.

Why not `manage.py runserver`?
-----------------------------
Django's development server handles every request in a fresh thread. Database
connections are thread-local, so each request opens a new MySQL connection.
Against Hostinger's shared MariaDB, that burns through the per-user
`max_connections_per_hour` limit (500) within minutes once the admin/user
panels start polling, and then every API call fails with error 1226.

Waitress serves requests from a fixed pool of worker threads. Each thread keeps
one Django database connection alive (`CONN_MAX_AGE` in config/settings/base.py,
with `CONN_HEALTH_CHECKS` enabled), so a handful of connections are reused all
hour instead of hundreds.

Usage:
    venv\\Scripts\\python.exe serve.py
Optional environment variables:
    GAMING_SERVE_HOST             default 127.0.0.1
    GAMING_SERVE_PORT             default 8000
    GAMING_SERVE_THREADS          default 4
    GAMING_SERVE_WAIT_DB          set to 1 to wait until MySQL accepts connections
    GAMING_SERVE_WAIT_DB_INTERVAL seconds between probes (default 300)
"""
import os
import time

import pymysql
from django.conf import settings
from waitress import serve

# Default to production for deployed servers; opt in to development explicitly.
_default_settings = (
    'config.settings.development'
    if os.getenv('GAMING_ENV', '').strip().lower() in ('development', 'dev', 'local', 'test')
    else 'config.settings.production'
)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', os.getenv('GAMING_SETTINGS_MODULE', _default_settings))

from config.wsgi import application


def database_ready():
    """Open (and immediately close) a single probe connection."""
    db = settings.DATABASES['default']
    try:
        conn = pymysql.connect(
            host=db['HOST'],
            port=int(db['PORT']),
            user=db['USER'],
            password=db['PASSWORD'],
            database=db['NAME'],
            connect_timeout=5,
        )
        conn.close()
        return True, None
    except Exception as exc:  # noqa: BLE001 - diagnostic probe
        return False, exc


def wait_for_database(interval):
    while True:
        ok, error = database_ready()
        if ok:
            print('[serve] database is reachable again, starting waitress', flush=True)
            return
        print(f'[serve] database not ready ({error}); retrying in {interval}s', flush=True)
        time.sleep(interval)


if __name__ == '__main__':
    # Railway (and most PaaS) inject PORT and require binding on 0.0.0.0.
    host = os.getenv('GAMING_SERVE_HOST') or ('0.0.0.0' if os.getenv('PORT') else '127.0.0.1')
    port = int(os.getenv('PORT') or os.getenv('GAMING_SERVE_PORT') or '8000')
    threads = max(1, int(os.getenv('GAMING_SERVE_THREADS', '4')))

    if os.getenv('GAMING_SERVE_WAIT_DB', '0').lower() in ('1', 'true', 'yes'):
        interval = max(30, int(os.getenv('GAMING_SERVE_WAIT_DB_INTERVAL', '300')))
        wait_for_database(interval)

    print(f'[serve] waitress listening on http://{host}:{port} (threads={threads})', flush=True)
    serve(application, host=host, port=port, threads=threads)
