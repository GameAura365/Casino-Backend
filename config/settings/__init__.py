"""
Settings Package Entry Point.

Only resolves a settings module when this package itself is used as
``DJANGO_SETTINGS_MODULE``. Importing a concrete submodule such as
``config.settings.test`` must not eagerly load another settings module, so the
heavy import is guarded.

Production is the safe default; local development must opt in explicitly with
``GAMING_ENV=development``. The wsgi/asgi/manage entrypoints already select
their module before Django imports anything.
"""
import os

_module = (os.getenv('DJANGO_SETTINGS_MODULE') or '').strip()

if not _module or _module == 'config.settings':
    env = (
        os.getenv('GAMING_ENV')
        or os.getenv('DJANGO_ENV')
        or 'production'
    ).strip().lower()

    if env == 'staging':
        from .staging import *  # noqa
    elif env in ('development', 'dev', 'local', 'test'):
        from .development import *  # noqa
    else:
        from .production import *  # noqa
