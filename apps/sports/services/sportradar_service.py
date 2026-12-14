"""
Sportradar Sports Events & Audio-Visual (AV) Streaming Integration Service.

Separates:
1. Sportradar Sports Data feeds (e.g., Cricket v2 via CRICKET_DATA_API_TOKEN)
2. Sportradar AV API (SPORTRADAR_AV_API_BASE_URL + SPORTRADAR_AV_API_TOKEN via Bearer auth)
3. Sportradar AVVPL Web Player Licence (SPORTRADAR_PLAYER_LICENSE_KEY)

No dummy stream URLs are returned. Sensitive AV Bearer tokens are never logged
or exposed to clients.
"""
from datetime import timedelta
import json
import logging
import re
from typing import Any, Dict, List, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.cricket.client import CricketApiError
from apps.cricket.services import CricketDataService
from apps.sports.models import SportsEvent, StreamingSession

logger = logging.getLogger(__name__)

VALID_EVENT_ID_RE = re.compile(r'^[A-Za-z0-9:_-]{3,128}$')
VALID_SPORTS = ('cricket', 'football', 'tennis')
VALID_STATUSES = ('live', 'upcoming', 'finished', 'cancelled')


class SportradarError(Exception):
    """Structured error raised by Sportradar integration operations."""

    def __init__(self, message: str, code: str = 'UPSTREAM_ERROR', status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class SportradarService:
    """Service layer for Sports Events synchronization and authorized AV stream lookup."""

    CACHE_EVENTS_KEY = 'sports:sportradar:events:v1'

    @staticmethod
    def validate_event_id(raw_event_id: str) -> str:
        clean_id = str(raw_event_id or '').strip()
        if clean_id.startswith('cric-'):
            clean_id = clean_id[5:]
        if not clean_id or not VALID_EVENT_ID_RE.match(clean_id):
            raise SportradarError(
                'Invalid event identifier format.',
                code='INVALID_EVENT_ID',
                status_code=400,
            )
        return clean_id

    @staticmethod
    def is_sportradar_av_enabled() -> bool:
        return bool(getattr(settings, 'SPORTRADAR_ENABLED', False))

    @staticmethod
    def get_av_config() -> Dict[str, Any]:
        return {
            'enabled': bool(getattr(settings, 'SPORTRADAR_ENABLED', False)),
            'av_base_url': str(getattr(settings, 'SPORTRADAR_AV_API_BASE_URL', '') or '').strip().rstrip('/'),
            'av_token': str(getattr(settings, 'SPORTRADAR_AV_API_TOKEN', '') or '').strip(),
            'player_license_key': str(getattr(settings, 'SPORTRADAR_PLAYER_LICENSE_KEY', '') or '').strip(),
            'allowed_stream_domains': tuple(
                getattr(
                    settings,
                    'SPORTRADAR_ALLOWED_STREAM_DOMAINS',
                    ('sportradar.com', 'sportradar.ag'),
                )
            ),
            'timeout_seconds': max(3, int(getattr(settings, 'SPORTRADAR_API_TIMEOUT_SECONDS', 10))),
        }

    @classmethod
    def is_authorized_stream_url(cls, stream_url: str) -> bool:
        """Strictly allow HTTPS URLs hosted on approved Sportradar stream domains."""
        raw = str(stream_url or '').strip()
        if not raw:
            return False
        parsed = urlparse(raw)
        if parsed.scheme != 'https' or not parsed.netloc:
            return False
        hostname = (parsed.hostname or '').lower()
        allowed_domains = cls.get_av_config()['allowed_stream_domains']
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
    def sync_cricket_events_to_db(cls) -> List[SportsEvent]:
        """
        Pull Cricket events via configured Sportradar Cricket service when available,
        returning persisted/synced SportsEvent instances without failing on disabled feed.
        """
        synced: List[SportsEvent] = []
        if not str(getattr(settings, 'CRICKET_DATA_API_TOKEN', '') or '').strip():
            return synced

        try:
            feed = CricketDataService.get_matches_feed(status_filter='all', limit=50)
        except CricketApiError as exc:
            logger.warning('Sportradar cricket event sync skipped: %s', exc.message)
            return synced

        for item in feed.get('matches') or []:
            ext_id = str(item.get('id') or '').strip()
            if not ext_id or not VALID_EVENT_ID_RE.match(ext_id):
                continue
            teams = item.get('teams') or []
            home = str((teams[0] if len(teams) > 0 else {}).get('name') or 'Home Team')[:150]
            away = str((teams[1] if len(teams) > 1 else {}).get('name') or 'Away Team')[:150]
            state = str(item.get('matchState') or 'upcoming').lower()
            status_val = state if state in VALID_STATUSES else SportsEvent.EventStatus.UPCOMING
            start_dt = cls._parse_start_time(item.get('dateTimeGMT'))

            obj, _ = SportsEvent.objects.update_or_create(
                external_event_id=ext_id,
                defaults={
                    'sport': SportsEvent.SportType.CRICKET,
                    'tournament': str(item.get('series') or '')[:200],
                    'home_team': home,
                    'away_team': away,
                    'start_time': start_dt,
                    'status': status_val,
                },
            )
            synced.append(obj)
        return synced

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

        if norm_sport in ('all', 'cricket'):
            cls.sync_cricket_events_to_db()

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
        av_cfg = cls.get_av_config()
        return {
            'events': events,
            'avIntegration': {
                'enabled': av_cfg['enabled'],
                'avApiConfigured': bool(av_cfg['av_base_url'] and av_cfg['av_token']),
                'playerLicenseConfigured': bool(av_cfg['player_license_key']),
            },
        }

    @classmethod
    def get_event_detail(cls, raw_event_id: str) -> SportsEvent:
        clean_id = cls.validate_event_id(raw_event_id)
        event = SportsEvent.objects.filter(external_event_id=clean_id).first()
        if event is None and clean_id.isdigit():
            event = SportsEvent.objects.filter(id=int(clean_id)).first()
        if event is None:
            cls.sync_cricket_events_to_db()
            event = SportsEvent.objects.filter(external_event_id=clean_id).first()
        if event is None:
            raise SportradarError(
                'Sports event not found.',
                code='EVENT_NOT_FOUND',
                status_code=404,
            )
        return event

    @classmethod
    def _request_av_stream_from_provider(cls, event: SportsEvent) -> Dict[str, Any]:
        """
        Query the configured Sportradar AV API endpoint using Bearer token auth.

        Provider-specific AV path template can be overridden via settings:
        `SPORTRADAR_AV_STREAM_PATH_TEMPLATE` (e.g. '/streams/{event_id}' or
        your contracted Sportradar AV endpoint path). Never invents dummy URLs.
        """
        cfg = cls.get_av_config()
        path_template = str(
            getattr(settings, 'SPORTRADAR_AV_STREAM_PATH_TEMPLATE', '') or ''
        ).strip()

        if not cfg['av_base_url'] or not cfg['av_token'] or not path_template:
            raise SportradarError(
                'Sportradar AV stream endpoint path or API credentials are not configured yet.',
                code='MISSING_AV_PROVIDER_ENDPOINT',
                status_code=503,
            )

        encoded_id = quote(event.external_event_id, safe='')
        rel_path = path_template.format(event_id=encoded_id, sport=quote(event.sport, safe='')).lstrip('/')
        url = f"{cfg['av_base_url']}/{rel_path}"

        req = Request(
            url,
            headers={
                'Authorization': f"Bearer {cfg['av_token']}",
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
                'Sportradar AV HTTP failure for event=%s status=%s',
                event.external_event_id,
                exc.code,
            )
            if exc.code in (401, 403):
                raise SportradarError(
                    'Unauthorized access to Sportradar AV stream.',
                    code='STREAM_UNAUTHORIZED',
                    status_code=403,
                ) from exc
            if exc.code == 404:
                raise SportradarError(
                    'No authorized video stream available for this event.',
                    code='STREAM_UNAVAILABLE',
                    status_code=404,
                ) from exc
            if exc.code == 410:
                raise SportradarError(
                    'Stream authorization has expired.',
                    code='STREAM_EXPIRED',
                    status_code=410,
                ) from exc
            if exc.code == 429:
                raise SportradarError(
                    'Sportradar AV API rate limit reached. Please retry shortly.',
                    code='RATE_LIMITED',
                    status_code=429,
                ) from exc
            raise SportradarError(
                f'Sportradar AV provider error (HTTP {exc.code}).',
                code='UPSTREAM_ERROR',
                status_code=502,
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            logger.warning(
                'Sportradar AV network error for event=%s: %s',
                event.external_event_id,
                type(exc).__name__,
            )
            raise SportradarError(
                'Unable to reach Sportradar AV streaming service.',
                code='NETWORK_ERROR',
                status_code=503,
            ) from exc

        try:
            payload = json.loads(raw_body)
        except ValueError as exc:
            raise SportradarError(
                'Invalid response received from Sportradar AV provider.',
                code='UPSTREAM_ERROR',
                status_code=502,
            ) from exc

        if not isinstance(payload, dict):
            raise SportradarError(
                'Unexpected Sportradar AV response format.',
                code='UPSTREAM_ERROR',
                status_code=502,
            )
        return payload

    @classmethod
    def get_authorized_stream(cls, event_id: str, user=None) -> Dict[str, Any]:
        """
        Validate event, verify Sportradar AV configuration & license, retrieve permitted
        stream payload without exposing AV Bearer tokens or persisting signed stream tokens.
        """
        event = cls.get_event_detail(event_id)
        cfg = cls.get_av_config()

        if not cfg['enabled']:
            StreamingSession.objects.create(
                event=event,
                user=user if getattr(user, 'is_authenticated', False) else None,
                stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED,
                stream_type=StreamingSession.StreamType.UNKNOWN,
            )
            raise SportradarError(
                'Sportradar Live Video Streaming is currently disabled pending commercial AV activation (SPORTRADAR_ENABLED=false).',
                code='SPORTRADAR_DISABLED',
                status_code=503,
            )

        if not cfg['player_license_key']:
            StreamingSession.objects.create(
                event=event,
                user=user if getattr(user, 'is_authenticated', False) else None,
                stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED,
                stream_type=StreamingSession.StreamType.UNKNOWN,
            )
            raise SportradarError(
                'Sportradar Player Licence Key (SPORTRADAR_PLAYER_LICENSE_KEY) is not configured.',
                code='MISSING_PLAYER_LICENSE',
                status_code=503,
            )

        if not cfg['av_base_url'] or not cfg['av_token']:
            StreamingSession.objects.create(
                event=event,
                user=user if getattr(user, 'is_authenticated', False) else None,
                stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED,
                stream_type=StreamingSession.StreamType.UNKNOWN,
            )
            raise SportradarError(
                'Sportradar AV API credentials are not configured.',
                code='MISSING_CREDENTIALS',
                status_code=503,
            )

        try:
            provider_data = cls._request_av_stream_from_provider(event)
        except SportradarError as exc:
            session_status = (
                StreamingSession.StreamStatus.UNAUTHORIZED
                if exc.code == 'STREAM_UNAUTHORIZED'
                else StreamingSession.StreamStatus.EXPIRED
                if exc.code == 'STREAM_EXPIRED'
                else StreamingSession.StreamStatus.SETUP_REQUIRED
                if exc.code in ('MISSING_AV_PROVIDER_ENDPOINT', 'MISSING_CREDENTIALS')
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
            or provider_data.get('configUrl')
            or ''
        ).strip()
        if not cls.is_authorized_stream_url(stream_url):
            StreamingSession.objects.create(
                event=event,
                user=user if getattr(user, 'is_authenticated', False) else None,
                stream_status=StreamingSession.StreamStatus.UNAUTHORIZED,
                stream_type=StreamingSession.StreamType.UNKNOWN,
            )
            raise SportradarError(
                'Stream URL was missing or outside authorized Sportradar domains.',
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
            raise SportradarError(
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

        return {
            'sessionId': session.id,
            'eventId': event.external_event_id,
            'streamStatus': session.stream_status,
            'streamType': session.stream_type,
            'streamUrl': stream_url,
            'playerLicenseKey': cfg['player_license_key'],
            'expiresAt': expires_at.isoformat(),
        }

