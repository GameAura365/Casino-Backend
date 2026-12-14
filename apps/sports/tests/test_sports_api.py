"""Tests for Sports Events & Sportradar AV Stream APIs (mocked HTTP only)."""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.sports.models import SportsEvent, StreamingSession
from apps.sports.services import SportradarError

User = get_user_model()


class SportsVideoApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.player = User.objects.create_user(
            username='sports_viewer',
            email='sports_viewer@example.com',
            phone='9511111111',
            password='Password@123',
            role='USER',
        )
        self.now = timezone.now()
        self.cricket_live = SportsEvent.objects.create(
            external_event_id='sr:match:90001',
            sport=SportsEvent.SportType.CRICKET,
            tournament='ICC League 2',
            home_team='Nepal',
            away_team='Canada',
            start_time=self.now,
            status=SportsEvent.EventStatus.LIVE,
        )
        self.football_upcoming = SportsEvent.objects.create(
            external_event_id='sr:match:90002',
            sport=SportsEvent.SportType.FOOTBALL,
            tournament='Premier League',
            home_team='Arsenal',
            away_team='Chelsea',
            start_time=self.now + timedelta(days=1),
            status=SportsEvent.EventStatus.UPCOMING,
        )
        self.tennis_live = SportsEvent.objects.create(
            external_event_id='sr:match:90003',
            sport=SportsEvent.SportType.TENNIS,
            tournament='ATP Masters',
            home_team='Alcaraz',
            away_team='Sinner',
            start_time=self.now,
            status=SportsEvent.EventStatus.LIVE,
        )

    @override_settings(CRICKET_DATA_API_TOKEN='')
    def test_events_list_and_filters(self):
        resp_all = self.client.get('/api/sports/events/')
        self.assertEqual(resp_all.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_all.data['data']['count'], 3)

        resp_cricket = self.client.get('/api/sports/events/?sport=cricket&status=live')
        self.assertEqual(resp_cricket.status_code, status.HTTP_200_OK)
        events = resp_cricket.data['data']['events']
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['eventId'], 'sr:match:90001')

        resp_tour = self.client.get('/api/sports/events/?tournament=Premier')
        self.assertEqual(len(resp_tour.data['data']['events']), 1)
        self.assertEqual(resp_tour.data['data']['events'][0]['sport'], 'football')

    @override_settings(CRICKET_DATA_API_TOKEN='')
    def test_event_detail_and_invalid_id(self):
        ok = self.client.get('/api/sports/events/sr:match:90001/')
        self.assertEqual(ok.status_code, status.HTTP_200_OK)
        self.assertEqual(ok.data['data']['event']['name'], 'Nepal vs Canada')

        bad = self.client.get('/api/sports/events/bad$$event/')
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(bad.data['errors']['code'], 'INVALID_EVENT_ID')

        missing = self.client.get('/api/sports/events/sr:match:999999/')
        self.assertEqual(missing.status_code, status.HTTP_404_NOT_FOUND)

    def test_stream_endpoint_requires_authentication(self):
        unauth = self.client.get('/api/sports/events/sr:match:90001/stream/')
        self.assertEqual(unauth.status_code, status.HTTP_401_UNAUTHORIZED)

    @override_settings(
        CRICKET_DATA_API_TOKEN='',
        SPORTRADAR_ENABLED=False,
        SPORTRADAR_AV_API_BASE_URL='',
        SPORTRADAR_AV_API_TOKEN='',
        SPORTRADAR_PLAYER_LICENSE_KEY='',
    )
    def test_stream_disabled_or_missing_credentials(self):
        self.client.force_authenticate(user=self.player)
        disabled = self.client.get('/api/sports/events/sr:match:90001/stream/')
        self.assertEqual(disabled.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(disabled.data['errors']['code'], 'SPORTRADAR_DISABLED')
        self.assertEqual(
            StreamingSession.objects.filter(
                event=self.cricket_live,
                stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED,
            ).count(),
            1,
        )

    @override_settings(
        CRICKET_DATA_API_TOKEN='',
        SPORTRADAR_ENABLED=True,
        SPORTRADAR_AV_API_BASE_URL='https://av.sportradar.com/v1',
        SPORTRADAR_AV_API_TOKEN='secret-av-bearer-token',
        SPORTRADAR_PLAYER_LICENSE_KEY='',
    )
    def test_stream_missing_player_license_key(self):
        self.client.force_authenticate(user=self.player)
        resp = self.client.get('/api/sports/events/sr:match:90001/stream/')
        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(resp.data['errors']['code'], 'MISSING_PLAYER_LICENSE')
        self.assertNotIn('secret-av-bearer-token', str(resp.content))

    @override_settings(
        CRICKET_DATA_API_TOKEN='',
        SPORTRADAR_ENABLED=True,
        SPORTRADAR_AV_API_BASE_URL='https://av.sportradar.com/v1',
        SPORTRADAR_AV_API_TOKEN='secret-av-bearer-token',
        SPORTRADAR_PLAYER_LICENSE_KEY='licensed-player-key-123',
        SPORTRADAR_AV_STREAM_PATH_TEMPLATE='/events/{event_id}/stream.json',
    )
    def test_authorized_stream_success_and_upstream_errors(self):
        self.client.force_authenticate(user=self.player)
        expires = (timezone.now() + timedelta(minutes=10)).isoformat()

        with patch(
            'apps.sports.services.sportradar_service.SportradarService._request_av_stream_from_provider',
            return_value={
                'streamUrl': 'https://stream.sportradar.com/hls/live/master.m3u8',
                'streamType': 'LIVE',
                'expiresAt': expires,
            },
        ):
            ok = self.client.get('/api/sports/events/sr:match:90001/stream/')
            self.assertEqual(ok.status_code, status.HTTP_200_OK)
            payload = ok.data['data']
            self.assertEqual(payload['streamStatus'], 'AVAILABLE')
            self.assertEqual(payload['streamType'], 'LIVE')
            self.assertEqual(payload['playerLicenseKey'], 'licensed-player-key-123')
            self.assertNotIn('secret-av-bearer-token', str(ok.content))

        # Disallow non-Sportradar external stream domains
        with patch(
            'apps.sports.services.sportradar_service.SportradarService._request_av_stream_from_provider',
            return_value={
                'streamUrl': 'https://evil-untrusted-cdn.example/live.m3u8',
                'streamType': 'LIVE',
            },
        ):
            blocked = self.client.get('/api/sports/events/sr:match:90001/stream/')
            self.assertEqual(blocked.status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(blocked.data['errors']['code'], 'UNAUTHORIZED_STREAM_SOURCE')

        # Upstream rate-limit failure
        with patch(
            'apps.sports.services.sportradar_service.SportradarService._request_av_stream_from_provider',
            side_effect=SportradarError('Rate limit', code='RATE_LIMITED', status_code=429),
        ):
            limited = self.client.get('/api/sports/events/sr:match:90001/stream/')
            self.assertEqual(limited.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

