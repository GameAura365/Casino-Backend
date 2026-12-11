"""HTTP client for API-Football (API-Sports v3). Reads token strictly from settings."""
import json
import logging
from typing import Any, Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings

from .constants import DEFAULT_TIMEOUT_SECONDS

logger = logging.getLogger(__name__)


class FootballApiError(Exception):
    """Raised when Football API fails or returns an invalid payload."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class FootballDataClient:
    """Stateless wrapper around API-Football v3 endpoints."""

    @staticmethod
    def _get_config() -> tuple[str, str]:
        token = str(getattr(settings, 'FOOTBALL_DATA_API_TOKEN', '') or '').strip()
        base_url = str(
            getattr(settings, 'FOOTBALL_DATA_API_BASE_URL', 'https://v3.football.api-sports.io')
            or 'https://v3.football.api-sports.io'
        ).strip().rstrip('/')
        if not token:
            raise FootballApiError(
                'FOOTBALL_DATA_API_TOKEN is not configured in environment variables.',
                status_code=503,
            )
        return base_url, token

    @classmethod
    def fetch_endpoint(
        cls,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        timeout: int = DEFAULT_TIMEOUT_SECONDS,
    ) -> Dict[str, Any]:
        """Call API-Football endpoint without logging or exposing the API key."""
        base_url, token = cls._get_config()
        clean_endpoint = str(endpoint or '').lstrip('/')
        qs = ''
        if params:
            filtered = {k: v for k, v in params.items() if v is not None and v != ''}
            if filtered:
                qs = f'?{urlencode(filtered)}'

        url = f"{base_url}/{clean_endpoint}{qs}"
        request = Request(
            url,
            headers={
                'Accept': 'application/json',
                'x-apisports-key': token,
                'User-Agent': 'Aura365-Gaming-Backend/1.0',
            },
            method='GET',
        )

        try:
            with urlopen(request, timeout=timeout) as resp:
                raw_body = resp.read().decode('utf-8')
        except HTTPError as exc:
            logger.warning('Football API HTTP error on %s: status=%s', clean_endpoint, exc.code)
            raise FootballApiError(
                f'Football provider returned HTTP {exc.code}.',
                status_code=502,
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            logger.warning('Football API network error on %s: %s', clean_endpoint, type(exc).__name__)
            raise FootballApiError('Unable to reach Football provider.', status_code=503) from exc

        try:
            payload = json.loads(raw_body)
        except ValueError as exc:
            raise FootballApiError('Invalid JSON response from Football provider.', status_code=502) from exc

        if not isinstance(payload, dict):
            raise FootballApiError('Unexpected Football provider response.', status_code=502)

        errors = payload.get('errors')
        if isinstance(errors, dict) and errors:
            first_msg = next(iter(errors.values()), 'Football provider returned an error.')
            raise FootballApiError(str(first_msg), status_code=502)
        if isinstance(errors, list) and errors:
            raise FootballApiError(str(errors[0]), status_code=502)

        return payload

