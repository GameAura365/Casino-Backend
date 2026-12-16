"""
Provider-Agnostic Live Video Streaming & Sports Events Service.

Strictly separate from Betfair Vendor odds APIs:
- Reads LIVE_STREAMING_ENABLED, LIVE_STREAMING_API_BASE_URL,
  LIVE_STREAMING_API_TOKEN, LIVE_STREAMING_STREAM_PATH_TEMPLATE,
  LIVE_STREAMING_API_TIMEOUT_SECONDS, LIVE_STREAMING_ALLOWED_DOMAINS.
- Never invents or falls back to dummy stream URLs.
- Never logs or returns sensitive Bearer tokens to clients.
"""
from datetime import timedelta
import json
import logging
import re
import sys
from typing import Any, Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.sports.models import SportsEvent, StreamingSession

logger = logging.getLogger(__name__)

VALID_EVENT_ID_RE = re.compile(r'^[A-Za-z0-9:_-]{3,128}$')
VALID_SPORTS = ('cricket', 'football', 'tennis')
VALID_STATUSES = ('live', 'upcoming', 'finished', 'cancelled')


class VideoStreamingError(Exception):
    """Structured error raised by live video streaming integration operations."""

    def __init__(self, message: str, code: str = 'UPSTREAM_ERROR', status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class VideoStreamingService:
    """Service layer for Sports Events synchronization and authorized live stream lookup."""

    CACHE_SYNC_COOLDOWN_KEY = 'sports:vendor_sync_cooldown:v1'

    @classmethod
    def sync_vendor_events_to_db(cls, sport_filter: str = 'all') -> int:
        """
        Optionally sync live Cricket/Football/Tennis matches from BetfairVendorClient
        into SportsEvent so Live Streaming pages reflect real matches without creating
        fake matches when the vendor IP is not yet whitelisted.
        """
        if 'test' in sys.argv or cache.get(cls.CACHE_SYNC_COOLDOWN_KEY):
            return 0
        from .cricket_service import CricketVendorService
        from .football_service import FootballVendorService
        from .tennis_service import TennisVendorService
        from .betfair_vendor_client import BetfairVendorError

        services = {
            'cricket': CricketVendorService,
            'football': FootballVendorService,
            'tennis': TennisVendorService,
        }
        target_keys = (
            [sport_filter] if sport_filter in services else list(services.keys())
        )
        synced_count = 0
        for sp_key in target_keys:
            try:
                feed = services[sp_key].get_matches(refresh=False)
            except BetfairVendorError:
                cache.set(cls.CACHE_SYNC_COOLDOWN_KEY, True, timeout=60)
                break
            for item in (feed.get('matches') or [])[:30]:
                ext_id = str(item.get('eventId') or '').strip()
                if not ext_id or not VALID_EVENT_ID_RE.match(ext_id):
                    continue
                st = str(item.get('status') or 'upcoming').lower()
                status_val = st if st in VALID_STATUSES else SportsEvent.EventStatus.UPCOMING
                SportsEvent.objects.update_or_create(
                    external_event_id=ext_id,
                    defaults={
                        'sport': sp_key,
                        'tournament': str(item.get('competitionName') or '')[:200],
                        'home_team': str(item.get('homeTeam') or 'Home')[:150],
                        'away_team': str(item.get('awayTeam') or 'Away')[:150],
                        'start_time': cls._parse_start_time(item.get('openDate')),
                        'status': status_val,
                    },
                )
                synced_count += 1
        return synced_count

    @staticmethod
    def validate_event_id(raw_event_id: str) -> str:
        clean_id = str(raw_event_id or '').strip()
        if clean_id.startswith('cric-'):
            clean_id = clean_id[5:]
        if not clean_id or not VALID_EVENT_ID_RE.match(clean_id):
            raise VideoStreamingError(
                'Invalid event identifier format.',
                code='INVALID_EVENT_ID',
                status_code=400,
            )
        return clean_id

    @staticmethod
    def is_streaming_enabled() -> bool:
        return bool(getattr(settings, 'LIVE_STREAMING_ENABLED', False))

    @staticmethod
    def get_stream_config() -> Dict[str, Any]:
        return {
            'enabled': bool(getattr(settings, 'LIVE_STREAMING_ENABLED', False)),
            'embed_url_template': str(getattr(settings, 'LIVE_STREAMING_EMBED_URL_TEMPLATE', '') or '').strip(),
            'api_base_url': str(getattr(settings, 'LIVE_STREAMING_API_BASE_URL', '') or '').strip().rstrip('/'),
            'api_token': str(getattr(settings, 'LIVE_STREAMING_API_TOKEN', '') or '').strip(),
            'stream_path_template': str(getattr(settings, 'LIVE_STREAMING_STREAM_PATH_TEMPLATE', '') or '').strip(),
            'allowed_stream_domains': tuple(
                getattr(settings, 'LIVE_STREAMING_ALLOWED_DOMAINS', ())
            ),
            'timeout_seconds': max(3, int(getattr(settings, 'LIVE_STREAMING_API_TIMEOUT_SECONDS', 10))),
        }

    @classmethod
    def build_embed_url(cls, event_id: str, sport: str = 'cricket') -> Optional[str]:
        cfg = cls.get_stream_config()
        template = cfg['embed_url_template']
        if not cfg['enabled'] or not template:
            return None
        try:
            clean_id = cls.validate_event_id(event_id)
        except VideoStreamingError:
            return None
        candidate = template.format(
            event_id=quote(clean_id, safe=''),
            eventId=quote(clean_id, safe=''),
            sport=quote(str(sport or 'cricket'), safe=''),
        )
        return candidate if cls.is_authorized_stream_url(candidate) else None

    @classmethod
    def is_authorized_stream_url(cls, stream_url: str) -> bool:
        """Strictly allow HTTPS URLs hosted on explicitly approved streaming domains."""
        raw = str(stream_url or '').strip()
        if not raw:
            return False
        parsed = urlparse(raw)
        if parsed.scheme != 'https' or not parsed.netloc:
            return False
        hostname = (parsed.hostname or '').lower()
        allowed_domains = cls.get_stream_config()['allowed_stream_domains']
        if not allowed_domains:
            return False
        return any(
            hostname == domain.lower() or hostname.endswith(f'.{domain.lower()}')
            for domain in allowed_domains
        )

    @staticmethod
    def _parse_start_time(raw_dt: Optional[str]):
        if not raw_dt:
            return None
        parsed = parse_datetime(str(raw_dt))
        if parsed is not None and timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed, timezone.utc)
        return parsed

    @classmethod
    def list_events(
        cls,
        sport: str = 'all',
        status_filter: str = 'all',
        date_str: str = '',
        tournament: str = '',
    ) -> Dict[str, Any]:
        """List sports events filtered by sport, status, date, and tournament."""
        norm_sport = str(sport or 'all').strip().lower()
        norm_status = str(status_filter or 'all').strip().lower()
        norm_date = str(date_str or '').strip()
        norm_tournament = str(tournament or '').strip()

        cls.sync_vendor_events_to_db(norm_sport)

        qs = SportsEvent.objects.all()
        if norm_sport in VALID_SPORTS:
            qs = qs.filter(sport=norm_sport)
        if norm_status in VALID_STATUSES:
            qs = qs.filter(status=norm_status)
        if norm_date:
            qs = qs.filter(start_time__date=norm_date)
        if norm_tournament:
            qs = qs.filter(tournament__icontains=norm_tournament)

        events = list(qs[:100])
        cfg = cls.get_stream_config()
        return {
            'events': events,
            'streamConfig': {
                'enabled': cfg['enabled'],
                'providerConfigured': bool(
                    cfg['embed_url_template'] or (cfg['api_base_url'] and cfg['api_token'])
                ),
            },
        }

    @classmethod
    def get_event_detail(cls, raw_event_id: str) -> SportsEvent:
        clean_id = cls.validate_event_id(raw_event_id)
        event = SportsEvent.objects.filter(external_event_id=clean_id).first()
        if event is None and clean_id.isdigit():
            event = SportsEvent.objects.filter(id=int(clean_id)).first()
        if event is None:
            raise VideoStreamingError(
                'Sports event not found.',
                code='EVENT_NOT_FOUND',
                status_code=404,
            )
        return event

    @classmethod
    def _request_stream_from_provider(cls, event: SportsEvent) -> Dict[str, Any]:
        """
        Query the configured authorized live video provider API endpoint using Bearer auth.
        Requires `LIVE_STREAMING_STREAM_PATH_TEMPLATE` (e.g. '/streams/{event_id}').
        Never invents dummy stream URLs.
        """
        cfg = cls.get_stream_config()
        path_template = cfg['stream_path_template']

        if not cfg['api_base_url'] or not cfg['api_token'] or not path_template:
            raise VideoStreamingError(
                'Live video streaming endpoint path or API credentials are not configured yet.',
                code='MISSING_STREAM_PROVIDER_ENDPOINT',
                status_code=503,
            )

        encoded_id = quote(event.external_event_id, safe='')
        rel_path = path_template.format(event_id=encoded_id, sport=quote(event.sport, safe='')).lstrip('/')
        url = f"{cfg['api_base_url']}/{rel_path}"

        req = Request(
            url,
            headers={
                'Authorization': f"Bearer {cfg['api_token']}",
                'Accept': 'application/json',
                'User-Agent': 'Aura365-Gaming-Backend/1.0',
            },
            method='GET',
        )

        try:
            with urlopen(req, timeout=cfg['timeout_seconds']) as resp:
                raw_body = resp.read().decode('utf-8')
        except HTTPError as exc:
            logger.warning(
                'Live streaming API HTTP failure for event=%s status=%s',
                event.external_event_id,
                exc.code,
            )
            if exc.code in (401, 403):
                raise VideoStreamingError(
                    'Unauthorized access to live video stream.',
                    code='STREAM_UNAUTHORIZED',
                    status_code=403,
                ) from exc
            if exc.code == 404:
                raise VideoStreamingError(
                    'No authorized video stream available for this event.',
                    code='STREAM_UNAVAILABLE',
                    status_code=404,
                ) from exc
            if exc.code == 410:
                raise VideoStreamingError(
                    'Stream authorization has expired.',
                    code='STREAM_EXPIRED',
                    status_code=410,
                ) from exc
            if exc.code == 429:
                raise VideoStreamingError(
                    'Live streaming provider rate limit reached. Please retry shortly.',
                    code='RATE_LIMITED',
                    status_code=429,
                ) from exc
            raise VideoStreamingError(
                f'Live streaming provider error (HTTP {exc.code}).',
                code='UPSTREAM_ERROR',
                status_code=502,
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            logger.warning(
                'Live streaming API network error for event=%s: %s',
                event.external_event_id,
                type(exc).__name__,
            )
            raise VideoStreamingError(
                'Unable to reach live video streaming service.',
                code='NETWORK_ERROR',
                status_code=503,
            ) from exc

        try:
            payload = json.loads(raw_body)
        except ValueError as exc:
            raise VideoStreamingError(
                'Invalid response received from live video streaming provider.',
                code='UPSTREAM_ERROR',
                status_code=502,
            ) from exc

        if not isinstance(payload, dict):
            raise VideoStreamingError(
                'Unexpected live video streaming response format.',
                code='UPSTREAM_ERROR',
                status_code=502,
            )
        return payload

    @classmethod
    def get_authorized_stream(cls, event_id: str, user=None) -> Dict[str, Any]:
        """
        Validate event, verify streaming provider configuration, and retrieve permitted
        stream payload without exposing Bearer tokens or persisting signed stream URLs.
        """
        event = cls.get_event_detail(event_id)
        cfg = cls.get_stream_config()

        if not cfg['enabled']:
            StreamingSession.objects.create(
                event=event,
                user=user if getattr(user, 'is_authenticated', False) else None,
                stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED,
                stream_type=StreamingSession.StreamType.UNKNOWN,
            )
            raise VideoStreamingError(
                'Live Video Streaming is currently disabled pending licensed provider activation (LIVE_STREAMING_ENABLED=false).',
                code='STREAMING_DISABLED',
                status_code=503,
            )

        embed_template = cfg['embed_url_template']
        if embed_template:
            stream_url = embed_template.format(
                event_id=quote(event.external_event_id, safe=''),
                eventId=quote(event.external_event_id, safe=''),
                sport=quote(event.sport, safe=''),
            ).strip()
            if not cls.is_authorized_stream_url(stream_url):
                StreamingSession.objects.create(
                    event=event,
                    user=user if getattr(user, 'is_authenticated', False) else None,
                    stream_status=StreamingSession.StreamStatus.UNAUTHORIZED,
                    stream_type=StreamingSession.StreamType.UNKNOWN,
                )
                raise VideoStreamingError(
                    'Stream URL was missing or outside authorized streaming domains.',
                    code='UNAUTHORIZED_STREAM_SOURCE',
                    status_code=403,
                )

            stream_type = (
                StreamingSession.StreamType.LIVE
                if event.status == SportsEvent.EventStatus.LIVE
                else StreamingSession.StreamType.VOD
            )
            expires_at = timezone.now() + timedelta(hours=2)
            session = StreamingSession.objects.create(
                event=event,
                user=user if getattr(user, 'is_authenticated', False) else None,
                stream_status=StreamingSession.StreamStatus.AVAILABLE,
                stream_type=stream_type,
                expires_at=expires_at,
            )
            return {
                'sessionId': session.id,
                'eventId': event.external_event_id,
                'streamStatus': session.stream_status,
                'streamType': session.stream_type,
                'streamUrl': stream_url,
                'streamFormat': 'iframe',
                'expiresAt': expires_at.isoformat(),
            }

        if not cfg['api_base_url'] or not cfg['api_token']:
            StreamingSession.objects.create(
                event=event,
                user=user if getattr(user, 'is_authenticated', False) else None,
                stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED,
                stream_type=StreamingSession.StreamType.UNKNOWN,
            )
            raise VideoStreamingError(
                'Live video streaming API credentials are not configured.',
                code='MISSING_CREDENTIALS',
                status_code=503,
            )

        try:
            provider_data = cls._request_stream_from_provider(event)
        except VideoStreamingError as exc:
            session_status = (
                StreamingSession.StreamStatus.UNAUTHORIZED
                if exc.code == 'STREAM_UNAUTHORIZED'
                else StreamingSession.StreamStatus.EXPIRED
                if exc.code == 'STREAM_EXPIRED'
                else StreamingSession.StreamStatus.SETUP_REQUIRED
                if exc.code in ('MISSING_STREAM_PROVIDER_ENDPOINT', 'MISSING_CREDENTIALS')
                else StreamingSession.StreamStatus.UNAVAILABLE
            )
            StreamingSession.objects.create(
                event=event,
                user=user if getattr(user, 'is_authenticated', False) else None,
                stream_status=session_status,
                stream_type=StreamingSession.StreamType.UNKNOWN,
            )
            raise

        stream_url = str(
            provider_data.get('streamUrl')
            or provider_data.get('stream_url')
            or provider_data.get('hlsUrl')
            or provider_data.get('hls_url')
            or ''
        ).strip()
        if not cls.is_authorized_stream_url(stream_url):
            StreamingSession.objects.create(
                event=event,
                user=user if getattr(user, 'is_authenticated', False) else None,
                stream_status=StreamingSession.StreamStatus.UNAUTHORIZED,
                stream_type=StreamingSession.StreamType.UNKNOWN,
            )
            raise VideoStreamingError(
                'Stream URL was missing or outside authorized streaming domains.',
                code='UNAUTHORIZED_STREAM_SOURCE',
                status_code=403,
            )

        raw_type = str(provider_data.get('streamType') or provider_data.get('stream_type') or '').upper()
        stream_type = (
            raw_type
            if raw_type in (StreamingSession.StreamType.LIVE, StreamingSession.StreamType.VOD)
            else (
                StreamingSession.StreamType.LIVE
                if event.status == SportsEvent.EventStatus.LIVE
                else StreamingSession.StreamType.VOD
            )
        )
        expires_at = cls._parse_start_time(
            provider_data.get('expiresAt') or provider_data.get('expires_at')
        ) or (timezone.now() + timedelta(minutes=15))

        if expires_at <= timezone.now():
            StreamingSession.objects.create(
                event=event,
                user=user if getattr(user, 'is_authenticated', False) else None,
                stream_status=StreamingSession.StreamStatus.EXPIRED,
                stream_type=stream_type,
                expires_at=expires_at,
            )
            raise VideoStreamingError(
                'Authorized stream session has expired.',
                code='STREAM_EXPIRED',
                status_code=410,
            )

        # Persist non-sensitive session metadata only (do NOT store temporary URL/tokens in DB)
        session = StreamingSession.objects.create(
            event=event,
            user=user if getattr(user, 'is_authenticated', False) else None,
            stream_status=StreamingSession.StreamStatus.AVAILABLE,
            stream_type=stream_type,
            expires_at=expires_at,
        )

        raw_format = str(
            provider_data.get('streamFormat') or provider_data.get('stream_format') or ''
        ).strip().lower()
        if not raw_format:
            raw_format = 'hls' if '.m3u8' in stream_url.lower() else 'dash' if '.mpd' in stream_url.lower() else 'mp4'

        return {
            'sessionId': session.id,
            'eventId': event.external_event_id,
            'streamStatus': session.stream_status,
            'streamType': session.stream_type,
            'streamUrl': stream_url,
            'streamFormat': raw_format,
            'expiresAt': expires_at.isoformat(),
        }

