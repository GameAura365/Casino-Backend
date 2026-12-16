"""Tests for Sports Events & Provider-Agnostic Live Video Stream APIs (mocked HTTP only)."""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.sports.models import SportsEvent, StreamingSession
from apps.sports.services import VideoStreamingError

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
            external_event_id='ev:match:90001',
            sport=SportsEvent.SportType.CRICKET,
            tournament='ICC League 2',
            home_team='Nepal',
            away_team='Canada',
            start_time=self.now,
            status=SportsEvent.EventStatus.LIVE,
        )
        self.football_upcoming = SportsEvent.objects.create(
            external_event_id='ev:match:90002',
            sport=SportsEvent.SportType.FOOTBALL,
            tournament='Premier League',
            home_team='Arsenal',
            away_team='Chelsea',
            start_time=self.now + timedelta(days=1),
            status=SportsEvent.EventStatus.UPCOMING,
        )
        self.tennis_live = SportsEvent.objects.create(
            external_event_id='ev:match:90003',
            sport=SportsEvent.SportType.TENNIS,
            tournament='ATP Masters',
            home_team='Alcaraz',
            away_team='Sinner',
            start_time=self.now,
            status=SportsEvent.EventStatus.LIVE,
        )

    def test_events_list_and_filters(self):
        resp_all = self.client.get('/api/sports/events/')
        self.assertEqual(resp_all.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_all.data['data']['count'], 3)
        self.assertIn('streamConfig', resp_all.data['data'])

        resp_cricket = self.client.get('/api/sports/events/?sport=cricket&status=live')
        self.assertEqual(resp_cricket.status_code, status.HTTP_200_OK)
        events = resp_cricket.data['data']['events']
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['eventId'], 'ev:match:90001')

        resp_tour = self.client.get('/api/sports/events/?tournament=Premier')
        self.assertEqual(len(resp_tour.data['data']['events']), 1)
        self.assertEqual(resp_tour.data['data']['events'][0]['sport'], 'football')

    def test_event_detail_and_invalid_id(self):
        ok = self.client.get('/api/sports/events/ev:match:90001/')
        self.assertEqual(ok.status_code, status.HTTP_200_OK)
        self.assertEqual(ok.data['data']['event']['name'], 'Nepal vs Canada')

        bad = self.client.get('/api/sports/events/bad$$event/')
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(bad.data['errors']['code'], 'INVALID_EVENT_ID')

        missing = self.client.get('/api/sports/events/ev:match:999999/')
        self.assertEqual(missing.status_code, status.HTTP_404_NOT_FOUND)

    def test_stream_endpoint_requires_authentication(self):
        unauth = self.client.get('/api/sports/events/ev:match:90001/stream/')
        self.assertEqual(unauth.status_code, status.HTTP_401_UNAUTHORIZED)

    @override_settings(
        LIVE_STREAMING_ENABLED=False,
        LIVE_STREAMING_API_BASE_URL='',
        LIVE_STREAMING_API_TOKEN='',
    )
    def test_stream_disabled_or_missing_credentials(self):
        self.client.force_authenticate(user=self.player)
        disabled = self.client.get('/api/sports/events/ev:match:90001/stream/')
        self.assertEqual(disabled.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(disabled.data['errors']['code'], 'STREAMING_DISABLED')
        self.assertEqual(
            StreamingSession.objects.filter(
                event=self.cricket_live,
                stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED,
            ).count(),
            1,
        )

    @override_settings(
        LIVE_STREAMING_ENABLED=True,
        LIVE_STREAMING_EMBED_URL_TEMPLATE='',
        LIVE_STREAMING_API_BASE_URL='https://stream-api.example.com/v1',
        LIVE_STREAMING_API_TOKEN='',
    )
    def test_stream_missing_credentials(self):
        self.client.force_authenticate(user=self.player)
        resp = self.client.get('/api/sports/events/ev:match:90001/stream/')
        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(resp.data['errors']['code'], 'MISSING_CREDENTIALS')

    @override_settings(
        LIVE_STREAMING_ENABLED=True,
        LIVE_STREAMING_EMBED_URL_TEMPLATE='',
        LIVE_STREAMING_API_BASE_URL='https://stream-api.example.com/v1',
        LIVE_STREAMING_API_TOKEN='secret-stream-bearer-token',
        LIVE_STREAMING_STREAM_PATH_TEMPLATE='/events/{event_id}/stream.json',
        LIVE_STREAMING_ALLOWED_DOMAINS=('cdn.example.com',),
    )
    def test_authorized_stream_success_and_upstream_errors(self):
        self.client.force_authenticate(user=self.player)
        expires = (timezone.now() + timedelta(minutes=10)).isoformat()

        with patch(
            'apps.sports.services.streaming_service.VideoStreamingService._request_stream_from_provider',
            return_value={
                'streamUrl': 'https://cdn.example.com/hls/live/master.m3u8',
                'streamType': 'LIVE',
                'expiresAt': expires,
            },
        ):
            ok = self.client.get('/api/sports/events/ev:match:90001/stream/')
            self.assertEqual(ok.status_code, status.HTTP_200_OK)
            payload = ok.data['data']
            self.assertEqual(payload['streamStatus'], 'AVAILABLE')
            self.assertEqual(payload['streamType'], 'LIVE')
            self.assertEqual(payload['streamFormat'], 'hls')
            self.assertEqual(payload['streamUrl'], 'https://cdn.example.com/hls/live/master.m3u8')
            self.assertNotIn('secret-stream-bearer-token', str(ok.content))

        # Disallow unapproved external stream domains
        with patch(
            'apps.sports.services.streaming_service.VideoStreamingService._request_stream_from_provider',
            return_value={
                'streamUrl': 'https://evil-untrusted-cdn.example/live.m3u8',
                'streamType': 'LIVE',
            },
        ):
            blocked = self.client.get('/api/sports/events/ev:match:90001/stream/')
            self.assertEqual(blocked.status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(blocked.data['errors']['code'], 'UNAUTHORIZED_STREAM_SOURCE')

        # Upstream rate-limit failure
        with patch(
            'apps.sports.services.streaming_service.VideoStreamingService._request_stream_from_provider',
            side_effect=VideoStreamingError('Rate limit', code='RATE_LIMITED', status_code=429),
        ):
            limited = self.client.get('/api/sports/events/ev:match:90001/stream/')
            self.assertEqual(limited.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    @override_settings(
        LIVE_STREAMING_ENABLED=True,
        LIVE_STREAMING_EMBED_URL_TEMPLATE='https://tv.tvscore.live/{event_id}',
        LIVE_STREAMING_ALLOWED_DOMAINS=('tv.tvscore.live',),
    )
    def test_iframe_embed_stream_url(self):
        self.client.force_authenticate(user=self.player)
        resp = self.client.get('/api/sports/events/ev:match:90001/stream/')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        payload = resp.data['data']
        self.assertEqual(payload['streamFormat'], 'iframe')
        self.assertEqual(payload['streamType'], 'LIVE')
        self.assertEqual(payload['streamUrl'], 'https://tv.tvscore.live/ev%3Amatch%3A90001')
