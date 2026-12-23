"""
Live Video Streaming & Sports Events Service (TVScore Live Integration).

Supports:
- Authorized iframe live streaming via configurable base URL
  (default: https://tv.tvscore.live/<eventId>).
- Syncing live & upcoming events from BetfairSportsService (and CricketDatabaseService
  when configured) into SportsEvent without blocking on provider unavailability.
- Audit logging via StreamingSession without storing sensitive playback tokens.
"""
from datetime import timedelta
import re
import sys
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.sports.models import SportsEvent, StreamingSession

VALID_EVENT_ID_RE = re.compile(r'^[A-Za-z0-9:_-]{3,160}$')
VALID_SPORTS = ('cricket', 'football', 'tennis', 'horse-racing', 'greyhound')
VALID_STATUSES = ('live', 'upcoming', 'finished', 'cancelled')


class VideoStreamingError(Exception):
    """Structured streaming error returned to views without exposing secrets."""

    def __init__(
        self,
        message: str,
        code: str = 'STREAMING_DISABLED',
        status_code: int = 503,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class VideoStreamingService:
    """Service layer for Sports Events listing & authorized TVScore live video streaming."""

    CACHE_SYNC_COOLDOWN_KEY = 'sports:provider_sync_cooldown:v1'

    @staticmethod
    def _split_match_teams(name: str) -> Tuple[str, str]:
        raw = str(name or '').strip()
        for sep in (' vs ', ' v ', ' VS ', ' V '):
            if sep in raw:
                left, right = raw.split(sep, 1)
                return (left.strip()[:150] or 'Team A', right.strip()[:150] or 'Team B')
        return (raw[:150] or 'Home', 'Away')

    @classmethod
    def sync_provider_events_to_db(cls, sport_filter: str = 'all') -> int:
        if 'test' in sys.argv or cache.get(cls.CACHE_SYNC_COOLDOWN_KEY):
            return 0

        synced_count = 0
        sports_to_sync: List[str] = (
            [sport_filter]
            if sport_filter in VALID_SPORTS
            else ['cricket', 'football', 'tennis', 'horse-racing', 'greyhound']
        )

        # 1. Sync from Betfair Vendor service across enabled sports
        if getattr(settings, 'BETFAIR_VENDOR_ENABLED', True):
            from .betfair_sports_service import BetfairSportsService
            from .betfair_vendor_client import BetfairVendorError

            had_vendor_error = False
            for sp in sports_to_sync:
                try:
                    feed = BetfairSportsService.get_matches(sp, status_filter='all', refresh=False)
                except BetfairVendorError:
                    had_vendor_error = True
                    continue
                for item in (feed.get('matches') or [])[:25]:
                    ext_id = str(item.get('eventId') or '').strip()
                    if not ext_id or not VALID_EVENT_ID_RE.match(ext_id):
                        continue
                    home, away = cls._split_match_teams(str(item.get('name') or ''))
                    st = str(item.get('status') or 'upcoming').lower()
                    status_val = st if st in VALID_STATUSES else SportsEvent.EventStatus.UPCOMING
                    SportsEvent.objects.update_or_create(
                        external_event_id=ext_id,
                        defaults={
                            'sport': sp,
                            'tournament': str(item.get('competitionName') or '')[:200],
                            'home_team': home,
                            'away_team': away,
                            'start_time': cls._parse_start_time(item.get('openDate')),
                            'status': status_val,
                        },
                    )
                    synced_count += 1
            if had_vendor_error and synced_count == 0:
                cache.set(cls.CACHE_SYNC_COOLDOWN_KEY, True, timeout=60)

        # 2. Optional Cricket Database supplement if configured
        from .cricket_service import CricketDatabaseService, SportsProviderError

        if sport_filter in ('all', '', 'cricket') and CricketDatabaseService.is_configured():
            try:
                feed = CricketDatabaseService.get_matches(refresh=False)
            except SportsProviderError:
                feed = {}
            for item in (feed.get('matches') or [])[:25]:
                ext_id = str(item.get('eventId') or '').strip()
                if not ext_id or not VALID_EVENT_ID_RE.match(ext_id):
                    continue
                st = str(item.get('status') or 'completed').lower()
                status_val = st if st in VALID_STATUSES else SportsEvent.EventStatus.FINISHED
                SportsEvent.objects.update_or_create(
                    external_event_id=ext_id,
                    defaults={
                        'sport': 'cricket',
                        'tournament': str(item.get('competitionName') or '')[:200],
                        'home_team': str(item.get('homeTeam') or 'Team 1')[:150],
                        'away_team': str(item.get('awayTeam') or 'Team 2')[:150],
                        'start_time': cls._parse_start_time(item.get('openDate')),
                        'status': status_val,
                    },
                )
                synced_count += 1
        return synced_count

    @staticmethod
    def validate_event_id(raw_event_id: str) -> str:
        clean_id = str(raw_event_id or '').strip()
        if not clean_id or not VALID_EVENT_ID_RE.match(clean_id):
            raise VideoStreamingError('Invalid event identifier format.', code='INVALID_EVENT_ID', status_code=400)
        return clean_id

    @staticmethod
    def is_streaming_enabled() -> bool:
        return bool(getattr(settings, 'SPORTS_STREAMING_ENABLED', True))

    @staticmethod
    def get_stream_base_url() -> str:
        return str(getattr(settings, 'SPORTS_STREAMING_BASE_URL', 'https://tv.tvscore.live') or '').strip().rstrip('/')

    @classmethod
    def get_stream_config(cls) -> Dict[str, Any]:
        enabled = cls.is_streaming_enabled()
        base_url = cls.get_stream_base_url()
        provider = str(getattr(settings, 'SPORTS_STREAMING_PROVIDER', 'tvscore') or 'tvscore').strip().lower()
        configured = bool(enabled and base_url)
        return {
            'enabled': configured,
            'provider': provider if configured else 'unconfigured',
            'providerConfigured': configured,
            'streamFormat': 'iframe' if configured else '',
            'allowedEmbedOrigins': list(getattr(settings, 'SPORTS_STREAMING_ALLOWED_ORIGINS', ['https://aura365.org'])),
        }

    @classmethod
    def build_stream_url(cls, event_id: str) -> str:
        base_url = cls.get_stream_base_url()
        if not base_url:
            raise VideoStreamingError(
                'Live Video Streaming base URL is not configured.',
                code='MISSING_CREDENTIALS',
                status_code=503,
            )
        return f"{base_url}/{quote(str(event_id).strip(), safe='')}"

    @staticmethod
    def _parse_start_time(raw_dt: Optional[str]):
        if not raw_dt:
            return None
        parsed = parse_datetime(str(raw_dt))
        if parsed is not None and timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed, timezone.utc)
        return parsed

    @classmethod
    def list_events(cls, sport: str = 'all', status_filter: str = 'all', date_str: str = '', tournament: str = '') -> Dict[str, Any]:
        norm_sport = str(sport or 'all').strip().lower()
        norm_status = str(status_filter or 'all').strip().lower()
        norm_date = str(date_str or '').strip()
        norm_tournament = str(tournament or '').strip()

        cls.sync_provider_events_to_db(norm_sport)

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
        return {
            'events': events,
            'streamConfig': cls.get_stream_config(),
        }

    @classmethod
    def get_event_detail(cls, raw_event_id: str) -> SportsEvent:
        clean_id = cls.validate_event_id(raw_event_id)
        event = SportsEvent.objects.filter(external_event_id=clean_id).first()
        if event is None and clean_id.isdigit():
            event = SportsEvent.objects.filter(id=int(clean_id)).first()
        if event is None:
            raise VideoStreamingError('Sports event not found.', code='EVENT_NOT_FOUND', status_code=404)
        return event

    @classmethod
    def get_or_register_event(
        cls,
        raw_event_id: str,
        *,
        sport: str = '',
        event_name: str = '',
        tournament: str = '',
    ) -> SportsEvent:
        clean_id = cls.validate_event_id(raw_event_id)
        event = SportsEvent.objects.filter(external_event_id=clean_id).first()
        if event is None and clean_id.isdigit():
            event = SportsEvent.objects.filter(id=int(clean_id)).first()
        if event is not None:
            return event

        norm_sport = str(sport or 'cricket').strip().lower()
        if norm_sport not in VALID_SPORTS:
            norm_sport = 'cricket'
        home, away = cls._split_match_teams(event_name or f'Match {clean_id}')
        return SportsEvent.objects.create(
            external_event_id=clean_id,
            sport=norm_sport,
            tournament=str(tournament or '')[:200],
            home_team=home,
            away_team=away,
            start_time=timezone.now(),
            status=SportsEvent.EventStatus.LIVE,
        )

    @classmethod
    def get_authorized_stream(
        cls,
        event_id: str,
        user=None,
        region: str = '',
        device: str = 'DESKTOP',
        dma: str = '',
        sport: str = '',
        event_name: str = '',
        tournament: str = '',
    ) -> Dict[str, Any]:
        clean_id = cls.validate_event_id(event_id)

        if not cls.is_streaming_enabled():
            event = cls.get_event_detail(clean_id)
            StreamingSession.objects.create(
                event=event,
                user=user if getattr(user, 'is_authenticated', False) else None,
                stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED,
                stream_type=StreamingSession.StreamType.UNKNOWN,
            )
            raise VideoStreamingError(
                'Live Video Streaming is currently disabled in server configuration.',
                code='STREAMING_DISABLED',
                status_code=503,
            )

        base_url = cls.get_stream_base_url()
        if not base_url:
            event = cls.get_event_detail(clean_id)
            StreamingSession.objects.create(
                event=event,
                user=user if getattr(user, 'is_authenticated', False) else None,
                stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED,
                stream_type=StreamingSession.StreamType.UNKNOWN,
            )
            raise VideoStreamingError(
                'Live Video Streaming provider URL is not configured.',
                code='MISSING_CREDENTIALS',
                status_code=503,
            )

        event = cls.get_or_register_event(
            clean_id,
            sport=sport,
            event_name=event_name,
            tournament=tournament,
        )
        ttl_seconds = max(60, int(getattr(settings, 'SPORTS_STREAMING_TOKEN_TTL_SECONDS', 1800)))
        expires_at = timezone.now() + timedelta(seconds=ttl_seconds)

        session = StreamingSession.objects.create(
            event=event,
            user=user if getattr(user, 'is_authenticated', False) else None,
            stream_status=StreamingSession.StreamStatus.AVAILABLE,
            stream_type=StreamingSession.StreamType.LIVE,
            expires_at=expires_at,
        )

        provider = str(getattr(settings, 'SPORTS_STREAMING_PROVIDER', 'tvscore') or 'tvscore').strip().lower()
        return {
            'sessionId': session.id,
            'eventId': event.external_event_id,
            'eventName': event.name,
            'sport': event.sport,
            'provider': provider,
            'streamStatus': StreamingSession.StreamStatus.AVAILABLE,
            'streamType': StreamingSession.StreamType.LIVE,
            'streamUrl': cls.build_stream_url(event.external_event_id),
            'streamFormat': 'iframe',
            'maxPlayerSizePercentage': 100,
            'allowedEmbedOrigins': list(getattr(settings, 'SPORTS_STREAMING_ALLOWED_ORIGINS', ['https://aura365.org'])),
            'drm': None,
            'expiresAt': expires_at.isoformat(),
        }
