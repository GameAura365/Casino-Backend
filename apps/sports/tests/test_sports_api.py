"""Tests for Sports Events & Genius Sports Video-v3 (PRODPRM) Live/VOD Stream APIs (mocked HTTP only)."""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.sports.models import SportsEvent, StreamingSession
from apps.sports.services import GeniusVideoClient, VideoStreamingError

User = get_user_model()


class SportsVideoApiTests(TestCase):
    def setUp(self):
        cache.clear()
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
            external_event_id='1300290721',
            sport=SportsEvent.SportType.CRICKET,
            tournament='ICC League 2',
            home_team='Nepal',
            away_team='Canada',
            start_time=self.now,
            status=SportsEvent.EventStatus.LIVE,
        )
        self.football_upcoming = SportsEvent.objects.create(
            external_event_id='1300290722',
            sport=SportsEvent.SportType.FOOTBALL,
            tournament='Premier League',
            home_team='Arsenal',
            away_team='Chelsea',
            start_time=self.now + timedelta(days=1),
            status=SportsEvent.EventStatus.UPCOMING,
        )
        self.tennis_live = SportsEvent.objects.create(
            external_event_id='1300290723',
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
        self.assertEqual(resp_all.data['data']['streamConfig']['provider'], 'genius_video_v3')

        resp_cricket = self.client.get('/api/sports/events/?sport=cricket&status=live')
        self.assertEqual(resp_cricket.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_cricket.data['data']['events'][0]['eventId'], '1300290721')

        resp_tour = self.client.get('/api/sports/events/?tournament=Premier')
        self.assertEqual(len(resp_tour.data['data']['events']), 1)

    def test_event_detail_and_invalid_id(self):
        ok = self.client.get('/api/sports/events/1300290721/')
        self.assertEqual(ok.status_code, status.HTTP_200_OK)
        bad = self.client.get('/api/sports/events/bad$$event/')
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)
        missing = self.client.get('/api/sports/events/999999999/')
        self.assertEqual(missing.status_code, status.HTTP_404_NOT_FOUND)

    def test_stream_endpoint_requires_authentication(self):
        unauth = self.client.get('/api/sports/events/1300290721/stream/')
        self.assertEqual(unauth.status_code, status.HTTP_401_UNAUTHORIZED)

    @override_settings(GENIUS_VIDEO_ENABLED=False, GENIUS_VIDEO_API_KEY='', GENIUS_AUTH_USERNAME='', GENIUS_AUTH_PASSWORD='')
    def test_stream_disabled_records_setup_required(self):
        self.client.force_authenticate(user=self.player)
        disabled = self.client.get('/api/sports/events/1300290721/stream/')
        self.assertEqual(disabled.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(disabled.data['errors']['code'], 'STREAMING_DISABLED')
        self.assertEqual(StreamingSession.objects.filter(event=self.cricket_live, stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED).count(), 1)

    @override_settings(GENIUS_VIDEO_ENABLED=True, GENIUS_VIDEO_API_BASE_URL='https://api.geniussports.com/Video-v3/PRODPRM', GENIUS_AUTH_API_URL='https://api.geniussports.com/Auth-v1/PROD/login', GENIUS_VIDEO_API_KEY='only-key-no-user', GENIUS_AUTH_USERNAME='', GENIUS_AUTH_PASSWORD='')
    def test_stream_missing_credentials(self):
        self.client.force_authenticate(user=self.player)
        resp = self.client.get('/api/sports/events/1300290721/stream/')
        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(resp.data['errors']['code'], 'MISSING_CREDENTIALS')

    @override_settings(GENIUS_VIDEO_ENABLED=True, GENIUS_VIDEO_API_BASE_URL='https://api.geniussports.com/Video-v3/PRODPRM', GENIUS_AUTH_API_URL='https://api.geniussports.com/Auth-v1/PROD/login', GENIUS_VIDEO_API_KEY='secret-genius-x-api-key', GENIUS_AUTH_USERNAME='genius_user', GENIUS_AUTH_PASSWORD='secret_genius_password', GENIUS_VIDEO_DEFAULT_REGION='IN', GENIUS_VIDEO_ALLOWED_DOMAINS=())
    def test_genius_video_v3_auth_fixture_and_hls_delivery(self):
        self.client.force_authenticate(user=self.player)
        expires = (timezone.now() + timedelta(minutes=15)).isoformat()

        def fake_http_call(url, method='GET', headers=None, json_body=None, timeout=10):
            if url.endswith('/Auth-v1/PROD/login'):
                return {'IdToken': 'mock-cognito-id-token'}
            if '/fixtures/1300290721/live-streams/c8ed9f88/deliveries/hls/AKAMAI' in url:
                return {'url': 'https://cdn.akamai.example.com/live/master.m3u8', 'token': 'st=1700000000~exp=1700003600~acl=*~hmac=abc123', 'expiresAt': expires, 'drm': None}
            if url.endswith('/fixtures/1300290721'):
                return {
                    'id': 1300290721, 'name': 'Nepal v Canada', 'phase': 'IN_PLAY', 'bookingStatus': 'BOOKED',
                    'liveStreams': [{'id': 'c8ed9f88', 'permissions': [{'device': 'DESKTOP', 'region': 'IN', 'maxPlayerSizePercentage': 80}], 'dmas': [], 'deliveries': {'hls': [{'id': 'AKAMAI'}], 'dash': []}}],
                    'vodStreams': [],
                }
            raise AssertionError(f'Unexpected URL called: {url}')

        with patch.object(GeniusVideoClient, '_http_call', side_effect=fake_http_call):
            ok = self.client.get('/api/sports/events/1300290721/stream/?region=IN&device=DESKTOP')
            self.assertEqual(ok.status_code, status.HTTP_200_OK)
            payload = ok.data['data']
            self.assertEqual(payload['provider'], 'genius_video_v3')
            self.assertEqual(payload['streamFormat'], 'hls')
            self.assertEqual(payload['maxPlayerSizePercentage'], 80)
            self.assertNotIn('secret-genius-x-api-key', str(ok.content))

            denied = self.client.get('/api/sports/events/1300290721/stream/?region=US_CA&device=MOBILE')
            self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(denied.data['errors']['code'], 'STREAM_UNAUTHORIZED')

    @override_settings(GENIUS_VIDEO_ENABLED=True, GENIUS_VIDEO_API_BASE_URL='https://api.geniussports.com/Video-v3/PRODPRM', GENIUS_AUTH_API_URL='https://api.geniussports.com/Auth-v1/PROD/login', GENIUS_VIDEO_API_KEY='secret-genius-x-api-key', GENIUS_AUTH_USERNAME='genius_user', GENIUS_AUTH_PASSWORD='secret_genius_password', GENIUS_VIDEO_ALLOWED_DOMAINS=('trusted-cdn.geniussports.com',))
    def test_domain_allowlist_and_rate_limit(self):
        self.client.force_authenticate(user=self.player)
        with patch.object(GeniusVideoClient, 'request_stream_parameters', side_effect=VideoStreamingError('Blocked', code='UNAUTHORIZED_STREAM_SOURCE', status_code=403)):
            self.assertEqual(self.client.get('/api/sports/events/1300290721/stream/').status_code, status.HTTP_403_FORBIDDEN)
        with patch.object(GeniusVideoClient, 'request_stream_parameters', side_effect=VideoStreamingError('Rate limited', code='RATE_LIMITED', status_code=429)):
            self.assertEqual(self.client.get('/api/sports/events/1300290721/stream/').status_code, status.HTTP_429_TOO_MANY_REQUESTS)
