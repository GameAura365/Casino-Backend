"""
Genius Sports Video-v3 (PRODPRM) Live & VOD Streaming Service.

Official API reference:
- Explorer: https://explorer.api.geniussports.com/Video/v3/PRODPRM/public/
- Video Base URL: https://api.geniussports.com/Video-v3/PRODPRM
- Auth API: POST https://api.geniussports.com/Auth-v1/PROD/login
- Viewer Info (client-side helper): https://viewer-data.production.geniuslive.geniussports.com

Security rules:
- Server-to-server ONLY. Never expose `GENIUS_VIDEO_API_KEY`, Auth username/password,
  or `IdToken` to frontend code, responses, or logs.
"""
import base64
import ipaddress
import json
import logging
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime

logger = logging.getLogger('apps.sports')

VALID_DEVICES = ('DESKTOP', 'MOBILE', 'TABLET', 'OTT')


class VideoStreamingError(Exception):
    """Structured error raised by live video streaming integration operations."""

    def __init__(self, message: str, code: str = 'UPSTREAM_ERROR', status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class GeniusVideoClient:
    """Server-to-server client for Genius Sports Video-v3 API (PRODPRM)."""

    TOKEN_CACHE_KEY = 'genius:video:id_token:v1'
    FIXTURES_CACHE_PREFIX = 'genius:video:fixtures:v1:'
    REGIONS_CACHE_KEY = 'genius:video:regions:v1'

    @staticmethod
    def get_config() -> Dict[str, Any]:
        return {
            'enabled': bool(getattr(settings, 'GENIUS_VIDEO_ENABLED', False)),
            'api_base_url': str(
                getattr(settings, 'GENIUS_VIDEO_API_BASE_URL', 'https://api.geniussports.com/Video-v3/PRODPRM') or ''
            ).strip().rstrip('/'),
            'auth_api_url': str(
                getattr(settings, 'GENIUS_AUTH_API_URL', 'https://api.geniussports.com/Auth-v1/PROD/login') or ''
            ).strip(),
            'api_key': str(getattr(settings, 'GENIUS_VIDEO_API_KEY', '') or '').strip(),
            'auth_username': str(getattr(settings, 'GENIUS_AUTH_USERNAME', '') or '').strip(),
            'auth_password': str(getattr(settings, 'GENIUS_AUTH_PASSWORD', '') or '').strip(),
            'default_region': str(getattr(settings, 'GENIUS_VIDEO_DEFAULT_REGION', 'IN') or 'IN').strip().upper(),
            'timeout_seconds': max(3, int(getattr(settings, 'GENIUS_VIDEO_TIMEOUT_SECONDS', 10))),
            'fixtures_cache_seconds': max(10, int(getattr(settings, 'GENIUS_VIDEO_FIXTURES_CACHE_SECONDS', 60))),
            'allowed_domains': tuple(getattr(settings, 'GENIUS_VIDEO_ALLOWED_DOMAINS', ())),
        }

    @classmethod
    def is_configured(cls) -> bool:
        cfg = cls.get_config()
        return bool(
            cfg['api_base_url']
            and cfg['auth_api_url']
            and cfg['api_key']
            and cfg['auth_username']
            and cfg['auth_password']
        )

    @staticmethod
    def _parse_jwt_exp_seconds(token: str) -> int:
        try:
            parts = str(token).split('.')
            if len(parts) < 2:
                return 2700
            payload_b64 = parts[1] + '=' * (-len(parts[1]) % 4)
            decoded = json.loads(base64.urlsafe_b64decode(payload_b64.encode('ascii')).decode('utf-8'))
            exp = int(decoded.get('exp') or 0)
            now_ts = int(timezone.now().timestamp())
            ttl = exp - now_ts - 120
            return max(60, min(ttl, 3600))
        except Exception:
            return 2700

    @classmethod
    def _http_call(
        cls,
        url: str,
        method: str = 'GET',
        headers: Optional[Dict[str, str]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        timeout: int = 10,
    ) -> Dict[str, Any]:
        data_bytes = json.dumps(json_body).encode('utf-8') if json_body is not None else None
        req_headers = {
            'Accept': 'application/json',
            'User-Agent': 'Aura365-Gaming-Backend/1.0',
            **(headers or {}),
        }
        if json_body is not None:
            req_headers.setdefault('Content-Type', 'application/json')

        req = Request(url, data=data_bytes, headers=req_headers, method=method)
        try:
            with urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode('utf-8')
        except HTTPError as exc:
            logger.warning('Genius Video API HTTP error method=%s status=%s', method, exc.code)
            if exc.code == 401:
                raise VideoStreamingError('Genius Sports authentication rejected or expired.', code='AUTH_UNAUTHORIZED', status_code=401) from exc
            if exc.code == 403:
                raise VideoStreamingError('Access to this Genius Sports live stream is forbidden for the viewer region or subscription.', code='STREAM_UNAUTHORIZED', status_code=403) from exc
            if exc.code == 404:
                raise VideoStreamingError('No Genius Sports live or VOD stream is available for this fixture.', code='STREAM_UNAVAILABLE', status_code=404) from exc
            if exc.code == 410:
                raise VideoStreamingError('Genius Sports stream authorization has expired.', code='STREAM_EXPIRED', status_code=410) from exc
            if exc.code == 429:
                raise VideoStreamingError('Genius Sports rate limit reached. Please retry shortly.', code='RATE_LIMITED', status_code=429) from exc
            if exc.code == 400:
                raise VideoStreamingError('Invalid Genius Sports stream request parameters.', code='INVALID_REQUEST', status_code=400) from exc
            raise VideoStreamingError(f'Genius Sports video service error (HTTP {exc.code}).', code='UPSTREAM_ERROR', status_code=502) from exc
        except (URLError, TimeoutError, OSError) as exc:
            logger.warning('Genius Video API network failure method=%s err=%s', method, type(exc).__name__)
            raise VideoStreamingError('Unable to reach Genius Sports video streaming service.', code='NETWORK_ERROR', status_code=503) from exc

        try:
            payload = json.loads(raw)
        except ValueError as exc:
            raise VideoStreamingError('Invalid JSON response received from Genius Sports Video API.', code='UPSTREAM_ERROR', status_code=502) from exc

        if not isinstance(payload, dict):
            raise VideoStreamingError('Unexpected JSON format received from Genius Sports Video API.', code='UPSTREAM_ERROR', status_code=502)
        return payload

    @classmethod
    def get_id_token(cls, force_refresh: bool = False) -> str:
        cfg = cls.get_config()
        if not cfg['auth_api_url'] or not cfg['auth_username'] or not cfg['auth_password']:
            raise VideoStreamingError(
                'Genius Sports Auth-v1 credentials (GENIUS_AUTH_USERNAME / GENIUS_AUTH_PASSWORD) are not configured.',
                code='MISSING_CREDENTIALS',
                status_code=503,
            )

        if not force_refresh:
            cached = cache.get(cls.TOKEN_CACHE_KEY)
            if cached:
                return str(cached)

        data = cls._http_call(
            cfg['auth_api_url'],
            method='POST',
            json_body={'user': cfg['auth_username'], 'password': cfg['auth_password']},
            timeout=cfg['timeout_seconds'],
        )
        token = str(data.get('IdToken') or data.get('idToken') or '').strip()
        if not token:
            raise VideoStreamingError('Genius Sports authentication did not return an IdToken.', code='STREAM_UNAUTHORIZED', status_code=403)

        ttl = cls._parse_jwt_exp_seconds(token)
        cache.set(cls.TOKEN_CACHE_KEY, token, timeout=ttl)
        return token

    @classmethod
    def request_json(
        cls,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        retry_on_401: bool = True,
    ) -> Dict[str, Any]:
        cfg = cls.get_config()
        if not cls.is_configured():
            raise VideoStreamingError('Genius Sports Video-v3 credentials are not configured yet.', code='MISSING_CREDENTIALS', status_code=503)

        full_url = f"{cfg['api_base_url']}/{path.lstrip('/')}"
        if params:
            clean_params = {k: v for k, v in params.items() if v not in (None, '')}
            if clean_params:
                full_url = f"{full_url}?{urlencode(clean_params)}"

        id_token = cls.get_id_token(force_refresh=False)
        headers = {'x-api-key': cfg['api_key'], 'Authorization': id_token}
        try:
            return cls._http_call(full_url, method=method, headers=headers, json_body=json_body, timeout=cfg['timeout_seconds'])
        except VideoStreamingError as exc:
            if exc.code == 'AUTH_UNAUTHORIZED' and retry_on_401:
                cache.delete(cls.TOKEN_CACHE_KEY)
                headers['Authorization'] = cls.get_id_token(force_refresh=True)
                try:
                    return cls._http_call(full_url, method=method, headers=headers, json_body=json_body, timeout=cfg['timeout_seconds'])
                except VideoStreamingError as retry_exc:
                    if retry_exc.code == 'AUTH_UNAUTHORIZED':
                        raise VideoStreamingError('Unauthorized Genius Sports API credentials or expired token.', code='STREAM_UNAUTHORIZED', status_code=403) from retry_exc
                    raise
            if exc.code == 'AUTH_UNAUTHORIZED':
                raise VideoStreamingError('Unauthorized Genius Sports API credentials.', code='STREAM_UNAUTHORIZED', status_code=403) from exc
            raise

    @staticmethod
    def map_sport_name(raw_sport_name: str) -> Optional[str]:
        val = str(raw_sport_name or '').strip().lower()
        if 'cricket' in val:
            return 'cricket'
        if 'football' in val or 'soccer' in val:
            return 'football'
        if 'tennis' in val:
            return 'tennis'
        return None

    @staticmethod
    def map_phase_to_status(raw_phase: str) -> str:
        val = str(raw_phase or '').strip().upper()
        if val == 'IN_PLAY':
            return 'live'
        if val == 'PRE_MATCH':
            return 'upcoming'
        if val == 'RESULTED':
            return 'finished'
        return 'upcoming'

    @staticmethod
    def split_fixture_teams(name: str) -> Tuple[str, str]:
        raw = str(name or '').strip()
        for sep in (' vs ', ' v ', ' - '):
            if sep in raw:
                left, right = raw.split(sep, 1)
                return left.strip()[:150], right.strip()[:150]
        return raw[:150] or 'Home', 'Away'

    @classmethod
    def list_fixtures(cls, booking_status: str = 'BOOKED', phases: str = 'IN_PLAY,PRE_MATCH', limit: int = 50, from_date: str = '', to_date: str = '') -> List[Dict[str, Any]]:
        cfg = cls.get_config()
        cache_key = f"{cls.FIXTURES_CACHE_PREFIX}{booking_status}:{phases}:{limit}:{from_date}:{to_date}"
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
        data = cls.request_json('GET', '/fixtures', params={'bookingStatus': booking_status, 'phases': phases, 'limit': str(limit), 'fromDate': from_date, 'toDate': to_date})
        items = data.get('data') if isinstance(data.get('data'), list) else []
        cache.set(cache_key, items, timeout=cfg['fixtures_cache_seconds'])
        return items

    @classmethod
    def get_fixture_detail(cls, fixture_id: str) -> Dict[str, Any]:
        return cls.request_json('GET', f"/fixtures/{quote(str(fixture_id), safe='')}")

    @staticmethod
    def _matches_permission(stream_obj: Dict[str, Any], region: str, device: str, dma: str = '') -> Tuple[bool, int]:
        perms = stream_obj.get('permissions') or []
        dmas = stream_obj.get('dmas') or []
        if dmas and dma:
            allowed_dmas = {str(d.get('dma') or '').strip() for d in dmas if isinstance(d, dict)}
            if allowed_dmas and str(dma).strip() not in allowed_dmas:
                return False, 100
        if not perms:
            return True, 100
        norm_region = str(region or '').strip().upper()
        base_country = norm_region.split('_', 1)[0] if '_' in norm_region else norm_region
        norm_device = str(device or 'DESKTOP').strip().upper()
        for perm in perms:
            if not isinstance(perm, dict):
                continue
            p_reg = str(perm.get('region') or '').strip().upper()
            p_dev = str(perm.get('device') or '').strip().upper()
            if p_dev and p_dev != norm_device:
                continue
            if p_reg in (norm_region, base_country):
                raw_pct = perm.get('maxPlayerSizePercentage')
                pct = int(raw_pct) if isinstance(raw_pct, (int, float)) and 0 < raw_pct <= 100 else 100
                return True, pct
        return False, 100

    @classmethod
    def _pick_stream_target(cls, fixture: Dict[str, Any], region: str, device: str, dma: str = '') -> Dict[str, Any]:
        candidates: List[Tuple[str, Dict[str, Any]]] = []
        for s in (fixture.get('liveStreams') or []):
            if isinstance(s, dict):
                candidates.append(('live-streams', s))
        for s in (fixture.get('vodStreams') or []):
            if isinstance(s, dict):
                candidates.append(('vod-streams', s))
        if not candidates:
            raise VideoStreamingError('No active live or VOD streams are available for this fixture right now.', code='STREAM_UNAVAILABLE', status_code=404)

        has_delivery_candidate = False
        for kind, stream_obj in candidates:
            stream_id = str(stream_obj.get('id') or '').strip()
            deliveries = stream_obj.get('deliveries') if isinstance(stream_obj.get('deliveries'), dict) else {}
            hls_list = deliveries.get('hls') if isinstance(deliveries.get('hls'), list) else []
            dash_list = deliveries.get('dash') if isinstance(deliveries.get('dash'), list) else []
            protocol = ''
            delivery_id = ''
            if hls_list and isinstance(hls_list[0], dict) and hls_list[0].get('id'):
                protocol = 'hls'
                delivery_id = str(hls_list[0]['id']).strip()
            elif dash_list and isinstance(dash_list[0], dict) and dash_list[0].get('id') and kind == 'live-streams':
                protocol = 'dash'
                delivery_id = str(dash_list[0]['id']).strip()
            if not stream_id or not delivery_id:
                continue
            has_delivery_candidate = True
            permitted, max_pct = cls._matches_permission(stream_obj, region=region, device=device, dma=dma)
            if permitted:
                return {'streamKind': kind, 'streamId': stream_id, 'protocol': protocol, 'deliveryId': delivery_id, 'streamType': 'LIVE' if kind == 'live-streams' else 'VOD', 'maxPlayerSizePercentage': max_pct}
        if has_delivery_candidate:
            raise VideoStreamingError(f'Streaming is not licensed for region {region} on {device}.', code='STREAM_UNAUTHORIZED', status_code=403)
        raise VideoStreamingError('No supported HLS or DASH delivery sources are available for this stream.', code='STREAM_UNAVAILABLE', status_code=404)

    @classmethod
    def is_valid_playback_url(cls, stream_url: str) -> bool:
        raw = str(stream_url or '').strip()
        if not raw:
            return False
        parsed = urlparse(raw)
        if parsed.scheme != 'https' or not parsed.netloc:
            return False
        hostname = (parsed.hostname or '').lower()
        if hostname in ('localhost', '127.0.0.1', '::1'):
            return False
        try:
            ip_obj = ipaddress.ip_address(hostname)
            if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local:
                return False
        except ValueError:
            if hostname.endswith('.local') or hostname.endswith('.internal'):
                return False
        allowed_domains = cls.get_config()['allowed_domains']
        if allowed_domains:
            return any(hostname == domain.lower() or hostname.endswith(f'.{domain.lower()}') for domain in allowed_domains)
        return True

    @staticmethod
    def build_tokenized_stream_url(base_url: str, token: str) -> str:
        clean_url = str(base_url or '').strip()
        clean_token = str(token or '').strip().lstrip('?&')
        if not clean_url or not clean_token:
            return clean_url
        sep = '&' if '?' in clean_url else '?'
        return f"{clean_url}{sep}{clean_token}" if '=' in clean_token else f"{clean_url}{sep}token={quote(clean_token, safe='')}"

    @classmethod
    def request_stream_parameters(cls, fixture_id: str, end_user_session_id: str, region: str = '', device: str = 'DESKTOP', dma: str = '') -> Dict[str, Any]:
        cfg = cls.get_config()
        norm_region = (str(region or '').strip().upper() or cfg['default_region'])[:16]
        norm_device = str(device or 'DESKTOP').strip().upper()
        if norm_device not in VALID_DEVICES:
            norm_device = 'DESKTOP'

        fixture = cls.get_fixture_detail(fixture_id)
        target = cls._pick_stream_target(fixture, region=norm_region, device=norm_device, dma=dma)
        path = f"/fixtures/{quote(str(fixture_id), safe='')}/{target['streamKind']}/{quote(target['streamId'], safe='')}/deliveries/{target['protocol']}/{quote(target['deliveryId'], safe='')}"
        delivery_payload = cls.request_json('POST', path, json_body={'endUserSessionId': str(end_user_session_id)[:1024], 'device': norm_device, 'region': norm_region})
        final_url = cls.build_tokenized_stream_url(str(delivery_payload.get('url') or ''), str(delivery_payload.get('token') or ''))
        if not cls.is_valid_playback_url(final_url):
            raise VideoStreamingError('Returned Genius Sports stream URL failed HTTPS/domain safety checks.', code='UNAUTHORIZED_STREAM_SOURCE', status_code=403)
        raw_exp = delivery_payload.get('expiresAt')
        parsed_exp = parse_datetime(str(raw_exp)) if raw_exp else None
        if parsed_exp is not None and timezone.is_naive(parsed_exp):
            parsed_exp = timezone.make_aware(parsed_exp, timezone.utc)
        expires_at = parsed_exp or (timezone.now() + timedelta(minutes=15))
        return {
            'streamUrl': final_url,
            'streamFormat': target['protocol'],
            'streamType': target['streamType'],
            'expiresAt': expires_at,
            'maxPlayerSizePercentage': target['maxPlayerSizePercentage'],
            'drm': delivery_payload.get('drm') if isinstance(delivery_payload.get('drm'), dict) else None,
        }

