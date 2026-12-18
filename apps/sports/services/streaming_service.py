"""
Provider-Agnostic Sports Events & Video Streaming Placeholder Service.

All third-party live video streaming integrations have been removed until an
authorized video provider is explicitly configured. No fake streams are generated.
"""
import re
import sys
from typing import Any, Dict, Optional

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.sports.models import SportsEvent, StreamingSession

VALID_EVENT_ID_RE = re.compile(r'^[A-Za-z0-9:_-]{3,160}$')
VALID_SPORTS = ('cricket', 'football', 'tennis')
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
    """Service layer for Sports Events listing & unconfigured streaming status."""

    CACHE_SYNC_COOLDOWN_KEY = 'sports:provider_sync_cooldown:v1'

    @classmethod
    def sync_provider_events_to_db(cls, sport_filter: str = 'all') -> int:
        if 'test' in sys.argv or cache.get(cls.CACHE_SYNC_COOLDOWN_KEY):
            return 0
        from .cricket_service import CricketDatabaseService, SportsProviderError

        if sport_filter not in ('all', '', 'cricket') or not CricketDatabaseService.is_configured():
            return 0
        synced_count = 0
        try:
            feed = CricketDatabaseService.get_matches(refresh=False)
        except SportsProviderError:
            cache.set(cls.CACHE_SYNC_COOLDOWN_KEY, True, timeout=120)
            return 0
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
        return bool(getattr(settings, 'SPORTS_STREAMING_ENABLED', False))

    @staticmethod
    def get_stream_config() -> Dict[str, Any]:
        return {
            'enabled': False,
            'provider': 'unconfigured',
            'providerConfigured': False,
        }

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
    def get_authorized_stream(cls, event_id: str, user=None, region: str = '', device: str = 'DESKTOP', dma: str = '') -> Dict[str, Any]:
        event = cls.get_event_detail(event_id)
        StreamingSession.objects.create(
            event=event,
            user=user if getattr(user, 'is_authenticated', False) else None,
            stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED,
            stream_type=StreamingSession.StreamType.UNKNOWN,
        )
        raise VideoStreamingError(
            'Live Video Streaming is currently not configured pending an authorized video provider.',
            code='STREAMING_DISABLED',
            status_code=503,
        )
