"""
Genius Sports Video-v3 (PRODPRM) Event Sync & Authorized Playback Orchestrator.
"""
import hashlib
import hmac
import logging
import re
import sys
from typing import Any, Dict, Optional

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.sports.models import SportsEvent, StreamingSession

from .genius_video_service import GeniusVideoClient, VideoStreamingError

logger = logging.getLogger('apps.sports')

VALID_EVENT_ID_RE = re.compile(r'^[A-Za-z0-9:_-]{3,160}$')
VALID_SPORTS = ('cricket', 'football', 'tennis')
VALID_STATUSES = ('live', 'upcoming', 'finished', 'cancelled')


class VideoStreamingService:
    """Service layer for Sports Events synchronization and Genius Sports Video-v3 streams."""

    CACHE_SYNC_COOLDOWN_KEY = 'sports:provider_sync_cooldown:v1'
    CACHE_GENIUS_SYNC_COOLDOWN_KEY = 'sports:genius_sync_cooldown:v1'

    @classmethod
    def sync_genius_fixtures_to_db(cls) -> int:
        if 'test' in sys.argv or not cls.is_streaming_enabled() or not GeniusVideoClient.is_configured() or cache.get(cls.CACHE_GENIUS_SYNC_COOLDOWN_KEY):
            return 0
        try:
            fixtures = GeniusVideoClient.list_fixtures(booking_status='BOOKED', phases='IN_PLAY,PRE_MATCH', limit=50)
        except VideoStreamingError as exc:
            logger.warning('Genius fixture sync skipped: %s (%s)', exc.code, exc.message)
            cache.set(cls.CACHE_GENIUS_SYNC_COOLDOWN_KEY, True, timeout=60)
            return 0
        synced = 0
        for fx in fixtures:
            if not isinstance(fx, dict):
                continue
            fx_id = str(fx.get('id') or '').strip()
            sport_key = GeniusVideoClient.map_sport_name(fx.get('sportName') or '')
            if not fx_id or not sport_key or not VALID_EVENT_ID_RE.match(fx_id):
                continue
            home, away = GeniusVideoClient.split_fixture_teams(fx.get('name') or '')
            status_val = GeniusVideoClient.map_phase_to_status(fx.get('phase') or '')
            SportsEvent.objects.update_or_create(
                external_event_id=fx_id,
                defaults={
                    'sport': sport_key,
                    'tournament': str(fx.get('competitionName') or '')[:200],
                    'home_team': home,
                    'away_team': away,
                    'start_time': cls._parse_start_time(fx.get('startAt')),
                    'status': status_val,
                },
            )
            synced += 1
        return synced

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
        return bool(getattr(settings, 'GENIUS_VIDEO_ENABLED', False))

    @staticmethod
    def get_stream_config() -> Dict[str, Any]:
        cfg = GeniusVideoClient.get_config()
        return {
            'enabled': cfg['enabled'],
            'provider': 'genius_video_v3',
            'api_base_url': cfg['api_base_url'],
            'provider_configured': GeniusVideoClient.is_configured(),
            'default_region': cfg['default_region'],
            'timeout_seconds': cfg['timeout_seconds'],
        }

    @staticmethod
    def _parse_start_time(raw_dt: Optional[str]):
        if not raw_dt:
            return None
        parsed = parse_datetime(str(raw_dt))
        if parsed is not None and timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed, timezone.utc)
        return parsed

    @staticmethod
    def _build_end_user_session_id(user=None) -> str:
        uid = getattr(user, 'id', None) or 'anonymous'
        secret = str(getattr(settings, 'SECRET_KEY', 'aura365') or 'aura365').encode('utf-8')
        digest = hmac.new(secret, f'genius-video:{uid}'.encode('utf-8'), hashlib.sha256).hexdigest()
        return f'u-{digest[:40]}'

    @classmethod
    def list_events(cls, sport: str = 'all', status_filter: str = 'all', date_str: str = '', tournament: str = '') -> Dict[str, Any]:
        norm_sport = str(sport or 'all').strip().lower()
        norm_status = str(status_filter or 'all').strip().lower()
        norm_date = str(date_str or '').strip()
        norm_tournament = str(tournament or '').strip()

        cls.sync_genius_fixtures_to_db()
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
        cfg = cls.get_stream_config()
        return {
            'events': events,
            'streamConfig': {'enabled': cfg['enabled'], 'providerConfigured': cfg['provider_configured'], 'provider': cfg['provider']},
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
        cfg = cls.get_stream_config()

        if not cfg['enabled']:
            StreamingSession.objects.create(event=event, user=user if getattr(user, 'is_authenticated', False) else None, stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED, stream_type=StreamingSession.StreamType.UNKNOWN)
            raise VideoStreamingError('Live Video Streaming is currently disabled pending Genius Sports Video-v3 activation (GENIUS_VIDEO_ENABLED=false).', code='STREAMING_DISABLED', status_code=503)

        if not cfg['provider_configured']:
            StreamingSession.objects.create(event=event, user=user if getattr(user, 'is_authenticated', False) else None, stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED, stream_type=StreamingSession.StreamType.UNKNOWN)
            raise VideoStreamingError('Genius Sports Video-v3 credentials (GENIUS_VIDEO_API_KEY / GENIUS_AUTH_USERNAME / GENIUS_AUTH_PASSWORD) are not configured.', code='MISSING_CREDENTIALS', status_code=503)

        end_user_session_id = cls._build_end_user_session_id(user)
        try:
            stream_data = GeniusVideoClient.request_stream_parameters(fixture_id=event.external_event_id, end_user_session_id=end_user_session_id, region=region, device=device, dma=dma)
        except VideoStreamingError as exc:
            session_status = (
                StreamingSession.StreamStatus.UNAUTHORIZED if exc.code in ('STREAM_UNAUTHORIZED', 'UNAUTHORIZED_STREAM_SOURCE')
                else StreamingSession.StreamStatus.EXPIRED if exc.code == 'STREAM_EXPIRED'
                else StreamingSession.StreamStatus.SETUP_REQUIRED if exc.code == 'MISSING_CREDENTIALS'
                else StreamingSession.StreamStatus.UNAVAILABLE
            )
            StreamingSession.objects.create(event=event, user=user if getattr(user, 'is_authenticated', False) else None, stream_status=session_status, stream_type=StreamingSession.StreamType.UNKNOWN)
            raise

        expires_at = stream_data['expiresAt']
        if expires_at <= timezone.now():
            StreamingSession.objects.create(event=event, user=user if getattr(user, 'is_authenticated', False) else None, stream_status=StreamingSession.StreamStatus.EXPIRED, stream_type=stream_data['streamType'], expires_at=expires_at)
            raise VideoStreamingError('Authorized stream session has expired.', code='STREAM_EXPIRED', status_code=410)

        session = StreamingSession.objects.create(event=event, user=user if getattr(user, 'is_authenticated', False) else None, stream_status=StreamingSession.StreamStatus.AVAILABLE, stream_type=stream_data['streamType'], expires_at=expires_at)
        return {
            'sessionId': session.id,
            'eventId': event.external_event_id,
            'provider': 'genius_video_v3',
            'streamStatus': session.stream_status,
            'streamType': session.stream_type,
            'streamUrl': stream_data['streamUrl'],
            'streamFormat': stream_data['streamFormat'],
            'maxPlayerSizePercentage': stream_data.get('maxPlayerSizePercentage', 100),
            'drm': stream_data.get('drm'),
            'expiresAt': expires_at.isoformat(),
        }
