"""HTTP client for CricketData (CricAPI). Reads token strictly from Django settings."""
import json
import logging
from typing import Any, Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings

from .constants import DEFAULT_TIMEOUT_SECONDS

logger = logging.getLogger(__name__)


class CricketApiError(Exception):
    """Raised when CricketData API fails or returns an invalid payload."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class CricketDataClient:
    """Stateless wrapper around the CricketData v1 REST endpoints."""

    @staticmethod
    def _get_config() -> tuple[str, str]:
        token = str(getattr(settings, 'CRICKET_DATA_API_TOKEN', '') or '').strip()
        base_url = str(
            getattr(settings, 'CRICKET_DATA_API_BASE_URL', 'https://api.cricapi.com/v1')
            or 'https://api.cricapi.com/v1'
        ).strip().rstrip('/')
        if not token:
            raise CricketApiError(
                'CRICKET_DATA_API_TOKEN is not configured in environment variables.',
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
        """Call a CricketData endpoint without logging or exposing the API token."""
        base_url, token = cls._get_config()
        clean_endpoint = str(endpoint or '').lstrip('/')
        query_params: Dict[str, Any] = {'apikey': token}
        if params:
            for key, value in params.items():
                if value is not None and value != '':
                    query_params[key] = value

        url = f"{base_url}/{clean_endpoint}?{urlencode(query_params)}"
        request = Request(
            url,
            headers={
                'Accept': 'application/json',
                'User-Agent': 'Aura365-Gaming-Backend/1.0',
            },
            method='GET',
        )

        try:
            with urlopen(request, timeout=timeout) as resp:
                raw_body = resp.read().decode('utf-8')
        except HTTPError as exc:
            logger.warning('CricketData HTTP error on %s: status=%s', clean_endpoint, exc.code)
            raise CricketApiError(
                f'Cricket provider returned HTTP {exc.code}.',
                status_code=502,
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            logger.warning('CricketData network error on %s: %s', clean_endpoint, type(exc).__name__)
            raise CricketApiError('Unable to reach CricketData provider.', status_code=503) from exc

        try:
            payload = json.loads(raw_body)
        except ValueError as exc:
            raise CricketApiError('Invalid JSON response from CricketData provider.', status_code=502) from exc

        if not isinstance(payload, dict) or payload.get('status') != 'success':
            reason = (
                payload.get('reason')
                if isinstance(payload, dict)
                else 'Unexpected CricketData response.'
            )
            raise CricketApiError(str(reason or 'CricketData request failed.'), status_code=502)

        return payload

