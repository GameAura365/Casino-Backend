#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def main():
    """Run administrative tasks."""
    # Management commands default to local development settings. Set
    # GAMING_ENV=production (or --settings=config.settings.production) when
    # running against a production deployment.
    _default_settings = (
        'config.settings.production'
        if os.getenv('GAMING_ENV', '').strip().lower() in ('production', 'prod')
        else 'config.settings.development'
    )
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', os.getenv('GAMING_SETTINGS_MODULE', _default_settings))
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
