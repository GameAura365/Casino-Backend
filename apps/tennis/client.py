"""HTTP client for Live Tennis API v1. Reads token strictly from Django settings."""
import json
import logging
from typing import Any, Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings

from .constants import DEFAULT_TIMEOUT_SECONDS

logger = logging.getLogger(__name__)


class TennisApiError(Exception):
    """Raised when Live Tennis API fails or returns an invalid payload."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class TennisDataClient:
    """Stateless wrapper around Live Tennis API v1 endpoints."""

    @staticmethod
    def _get_config() -> tuple[str, str]:
        token = str(getattr(settings, 'TENNIS_DATA_API_TOKEN', '') or '').strip()
        base_url = str(
            getattr(settings, 'TENNIS_DATA_API_BASE_URL', 'https://api.livetennisapi.com/api/public/v1')
            or 'https://api.livetennisapi.com/api/public/v1'
        ).strip().rstrip('/')
        if not token:
            raise TennisApiError(
                'TENNIS_DATA_API_TOKEN is not configured in environment variables.',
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
        """Call Live Tennis API endpoint without logging or exposing the Bearer token."""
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
                'Authorization': f'Bearer {token}',
                'User-Agent': 'Aura365-Gaming-Backend/1.0',
            },
            method='GET',
        )

        try:
            with urlopen(request, timeout=timeout) as resp:
                raw_body = resp.read().decode('utf-8')
        except HTTPError as exc:
            logger.warning('Tennis API HTTP error on %s: status=%s', clean_endpoint, exc.code)
            raise TennisApiError(
                f'Tennis provider returned HTTP {exc.code}.',
                status_code=502,
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            logger.warning('Tennis API network error on %s: %s', clean_endpoint, type(exc).__name__)
            raise TennisApiError('Unable to reach Tennis provider.', status_code=503) from exc

        try:
            payload = json.loads(raw_body)
        except ValueError as exc:
            raise TennisApiError('Invalid JSON response from Tennis provider.', status_code=502) from exc

        if not isinstance(payload, dict):
            raise TennisApiError('Unexpected Tennis provider response.', status_code=502)

        if payload.get('error'):
            raise TennisApiError(str(payload.get('error')), status_code=502)

        return payload

