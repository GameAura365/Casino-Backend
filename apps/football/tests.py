"""Unit & API tests for Live Football Data integration (mocked upstream HTTP)."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

User = get_user_model()

SAMPLE_FOOTBALL_FIXTURES = {
    'get': 'fixtures',
    'errors': [],
    'results': 2,
    'response': [
        {
            'fixture': {
                'id': 1653979,
                'date': '2026-12-10T10:30:00+00:00',
                'venue': {'name': 'Emirates Stadium', 'city': 'London'},
                'status': {'long': 'Second Half', 'short': '2H', 'elapsed': 68},
            },
            'league': {
                'id': 39,
                'name': 'Premier League',
                'country': 'England',
                'logo': 'https://example.com/epl.png',
                'round': 'Regular Season - 16',
            },
            'teams': {
                'home': {'id': 42, 'name': 'Arsenal', 'logo': 'https://example.com/ars.png', 'winner': None},
                'away': {'id': 49, 'name': 'Chelsea', 'logo': 'https://example.com/che.png', 'winner': None},
            },
            'goals': {'home': 2, 'away': 1},
            'score': {'halftime': {'home': 1, 'away': 0}, 'fulltime': {'home': None, 'away': None}},
        },
        {
            'fixture': {
                'id': 1653980,
                'date': '2026-12-10T19:45:00+00:00',
                'venue': {'name': 'Camp Nou', 'city': 'Barcelona'},
                'status': {'long': 'Not Started', 'short': 'NS', 'elapsed': None},
            },
            'league': {
                'id': 140,
                'name': 'La Liga',
                'country': 'Spain',
                'logo': 'https://example.com/laliga.png',
                'round': 'Regular Season - 17',
            },
            'teams': {
                'home': {'id': 529, 'name': 'Barcelona', 'logo': 'https://example.com/fcb.png', 'winner': None},
                'away': {'id': 541, 'name': 'Real Madrid', 'logo': 'https://example.com/rm.png', 'winner': None},
            },
            'goals': {'home': None, 'away': None},
            'score': {'halftime': {'home': None, 'away': None}, 'fulltime': {'home': None, 'away': None}},
        },
    ],
}


@override_settings(FOOTBALL_DATA_API_TOKEN='test-football-token', FOOTBALL_DATA_CACHE_SECONDS=45)
class FootballDataApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username='foot_admin',
            email='foot_admin@example.com',
            phone='9510000001',
            password='Password@123',
            role='ADMIN',
            is_staff=True,
        )
        self.player = User.objects.create_user(
            username='foot_player',
            email='foot_player@example.com',
            phone='9510000002',
            password='Password@123',
            role='USER',
        )

    def test_matches_feed_normalization_and_cache_reuse(self):
        with patch(
            'apps.football.services.FootballDataClient.fetch_endpoint',
            return_value=SAMPLE_FOOTBALL_FIXTURES,
        ) as mock_fetch:
            resp1 = self.client.get('/api/football/matches/')
            self.assertEqual(resp1.status_code, status.HTTP_200_OK)
            data1 = resp1.data['data']
            self.assertFalse(data1['fromCache'])
            self.assertEqual(data1['counts']['live'], 1)
            self.assertEqual(data1['counts']['upcoming'], 1)
            self.assertEqual(data1['matches'][0]['scoreSummary'], "Arsenal 2 - 1 Chelsea (68')")
            self.assertEqual(data1['binaryMarkets'][0]['sportId'], 'football')
            self.assertTrue(data1['binaryMarkets'][0]['inPlay'])

            resp2 = self.client.get('/api/football/matches/')
            self.assertEqual(resp2.status_code, status.HTTP_200_OK)
            self.assertTrue(resp2.data['data']['fromCache'])
            self.assertEqual(mock_fetch.call_count, 1)

    def test_admin_football_matches_requires_admin_role(self):
        self.client.force_authenticate(user=self.player)
        self.assertEqual(self.client.get('/api/football/admin/matches/').status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        with patch('apps.football.services.FootballDataClient.fetch_endpoint', return_value=SAMPLE_FOOTBALL_FIXTURES):
            ok = self.client.get('/api/football/admin/matches/')
            self.assertEqual(ok.status_code, status.HTTP_200_OK)
            events = ok.data['data']['events']
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0]['sport'], 'Football')
            self.assertEqual(events[0]['status'], 'Live')
            self.assertEqual(events[1]['status'], 'Upcoming')

    @override_settings(FOOTBALL_DATA_API_TOKEN='')
    def test_missing_token_returns_503_cleanly(self):
        cache.clear()
        resp = self.client.get('/api/football/matches/')
        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertIn('FOOTBALL_DATA_API_TOKEN', resp.data['message'])

