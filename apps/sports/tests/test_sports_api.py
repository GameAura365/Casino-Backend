"""Tests for Sports Events & TVScore Live Streaming APIs."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.sports.models import SportsEvent, StreamingSession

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
        self.assertTrue(resp_all.data['data']['streamConfig']['enabled'])
        self.assertEqual(resp_all.data['data']['streamConfig']['provider'], 'tvscore')
        self.assertEqual(resp_all.data['data']['streamConfig']['streamFormat'], 'iframe')

        resp_cricket = self.client.get('/api/sports/events/?sport=cricket&status=live')
        self.assertEqual(resp_cricket.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_cricket.data['data']['events'][0]['eventId'], '1300290721')

        resp_tour = self.client.get('/api/sports/events/?tournament=Premier')
        self.assertEqual(len(resp_tour.data['data']['events']), 1)

        # Legacy Team B / Away synthetic rows must be excluded from listing
        SportsEvent.objects.create(
            external_event_id='268416',
            sport=SportsEvent.SportType.FOOTBALL,
            tournament='French Ligue 1',
            home_team='French Ligue 1',
            away_team='Team B',
            start_time=self.now,
            status=SportsEvent.EventStatus.LIVE,
        )
        resp_clean = self.client.get('/api/sports/events/')
        self.assertFalse(any(ev['eventId'] == '268416' for ev in resp_clean.data['data']['events']))

        # Completed / finished filter equivalence
        SportsEvent.objects.create(
            external_event_id='1300290724',
            sport=SportsEvent.SportType.CRICKET,
            tournament='Test Trophy',
            home_team='India',
            away_team='Australia',
            start_time=self.now - timedelta(days=2),
            status=SportsEvent.EventStatus.FINISHED,
        )
        resp_completed = self.client.get('/api/sports/events/?status=completed')
        self.assertEqual(len(resp_completed.data['data']['events']), 1)
        self.assertEqual(resp_completed.data['data']['events'][0]['eventId'], '1300290724')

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

    def test_stream_enabled_returns_tvscore_iframe_and_auto_registers(self):
        self.client.force_authenticate(user=self.player)
        ok = self.client.get('/api/sports/events/1300290721/stream/')
        self.assertEqual(ok.status_code, status.HTTP_200_OK)
        payload = ok.data['data']
        self.assertEqual(payload['provider'], 'tvscore')
        self.assertEqual(payload['streamFormat'], 'iframe')
        self.assertEqual(payload['streamStatus'], 'AVAILABLE')
        self.assertEqual(payload['streamUrl'], 'https://tv.tvscore.live/1300290721')
        self.assertEqual(
            StreamingSession.objects.filter(
                event=self.cricket_live,
                stream_status=StreamingSession.StreamStatus.AVAILABLE,
            ).count(),
            1,
        )

        # Auto-registers dynamic Betfair vendor event IDs cleanly
        dyn = self.client.get(
            '/api/sports/events/35864644/stream/?sport=cricket&eventName=Southern+Brave+v+MI+London'
        )
        self.assertEqual(dyn.status_code, status.HTTP_200_OK)
        self.assertEqual(dyn.data['data']['streamUrl'], 'https://tv.tvscore.live/35864644')
        self.assertTrue(SportsEvent.objects.filter(external_event_id='35864644').exists())

    @override_settings(SPORTS_STREAMING_ENABLED=False)
    def test_stream_disabled_records_setup_required(self):
        self.client.force_authenticate(user=self.player)
        disabled = self.client.get('/api/sports/events/1300290721/stream/')
        self.assertEqual(disabled.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(disabled.data['errors']['code'], 'STREAMING_DISABLED')
        self.assertEqual(
            StreamingSession.objects.filter(
                event=self.cricket_live,
                stream_status=StreamingSession.StreamStatus.SETUP_REQUIRED,
            ).count(),
            1,
        )
