"""
Development Environment Settings.

Safe defaults: debug pages and open CORS are opt-in via environment variables
so that accidentally running this module in production cannot expose them.
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# Reload .env with override=True in local development so Django StatReloader child
# processes pick up .env edits instead of inheriting stale parent os.environ values.
load_dotenv(Path(__file__).resolve().parent.parent.parent / '.env', override=True)

from .base import *

# Debug is OFF unless explicitly requested.
DEBUG = os.getenv('GAMING_DEBUG', 'False').strip().lower() in ('1', 'true', 'yes', 'on')

# Hosts come from ALLOWED_HOSTS (base.py). Only allow a wildcard when debugging.
ALLOWED_HOSTS = list(ALLOWED_HOSTS)
if DEBUG and os.getenv('GAMING_ALLOW_ALL_HOSTS', 'False').strip().lower() in ('1', 'true', 'yes', 'on'):
    ALLOWED_HOSTS = ['*']

# Open CORS is convenient for local panels but unsafe on a public server.
CORS_ALLOW_ALL_ORIGINS = DEBUG and os.getenv(
    'GAMING_CORS_ALLOW_ALL', 'False'
).strip().lower() in ('1', 'true', 'yes', 'on')

