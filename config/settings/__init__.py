"""
Settings Package Entry Point.
Dynamically resolves to development, staging, or production based on DJANGO_ENV.
"""
import os

env = os.getenv('DJANGO_ENV', 'development').lower()

if env == 'production':
    from .production import *  # noqa
elif env == 'staging':
    from .staging import *  # noqa
else:
    from .development import *  # noqa

