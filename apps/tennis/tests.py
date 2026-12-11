"""Unit & API tests for Live Tennis Data integration (mocked upstream HTTP)."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

User = get_user_model()

SAMPLE_TENNIS_MATCHES = {
    'meta': {'count': 2, 'total': 2},
    'data': [
        {
            'id': 231266,
            'court': 'Center Court',
            'format': 'BO3',
            'round': 'Quarterfinals',
            'status': 'live',
            'surface': 'hard',
            'tour': 'atp',
            'tournament': 'ATP Brisbane International',
            'tournament_id': '9100',
            'scheduled_time': '2026-12-10T08:00:00Z',
            'live_at': '2026-12-10T08:05:00Z',
            'players': {
                'p1': {'id': 101, 'name': 'Jannik Sinner', 'country': 'ITA', 'ranking': 1},
                'p2': {'id': 102, 'name': 'Carlos Alcaraz', 'country': 'ESP', 'ranking': 2},
            },
            'score': {
                'sets': [1, 0],
                'games': [[6, 4], [3, 2]],
                'points': ['30', '15'],
                'server': 1,
            },
        },
        {
            'id': 231267,
            'court': 'Ct 2',
            'format': 'BO3',
            'round': 'Semifinals',
            'status': 'scheduled',
            'surface': 'hard',
            'tour': 'wta',
            'tournament': 'WTA Adelaide Open',
            'tournament_id': '9101',
            'scheduled_time': '2026-12-10T14:00:00Z',
            'players': {
                'p1': {'id': 201, 'name': 'Iga Swiatek', 'country': 'POL', 'ranking': 1},
                'p2': {'id': 202, 'name': 'Aryna Sabalenka', 'country': 'BLR', 'ranking': 2},
            },
            'score': None,
        },
    ],
}


@override_settings(TENNIS_DATA_API_TOKEN='twjp_test_token', TENNIS_DATA_CACHE_SECONDS=30)
class TennisDataApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username='ten_admin',
            email='ten_admin@example.com',
            phone='9520000001',
            password='Password@123',
            role='ADMIN',
            is_staff=True,
        )
        self.player = User.objects.create_user(
            username='ten_player',
            email='ten_player@example.com',
            phone='9520000002',
            password='Password@123',
            role='USER',
        )

    def test_matches_feed_normalization_and_cache_reuse(self):
        with patch(
            'apps.tennis.services.TennisDataClient.fetch_endpoint',
            return_value=SAMPLE_TENNIS_MATCHES,
        ) as mock_fetch:
            resp1 = self.client.get('/api/tennis/matches/')
            self.assertEqual(resp1.status_code, status.HTTP_200_OK)
            data1 = resp1.data['data']
            self.assertFalse(data1['fromCache'])
            self.assertEqual(data1['counts']['live'], 1)
            self.assertEqual(data1['counts']['upcoming'], 1)
            self.assertEqual(data1['matches'][0]['scoreSummary'], '6-4, 3-2 [30-15]')
            self.assertTrue(data1['matches'][0]['players'][0]['serving'])
            self.assertEqual(data1['binaryMarkets'][0]['sportId'], 'tennis')

            resp2 = self.client.get('/api/tennis/matches/')
            self.assertEqual(resp2.status_code, status.HTTP_200_OK)
            self.assertTrue(resp2.data['data']['fromCache'])
            self.assertEqual(mock_fetch.call_count, 1)

    def test_admin_tennis_matches_requires_admin_role(self):
        self.client.force_authenticate(user=self.player)
        self.assertEqual(self.client.get('/api/tennis/admin/matches/').status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        with patch('apps.tennis.services.TennisDataClient.fetch_endpoint', return_value=SAMPLE_TENNIS_MATCHES):
            ok = self.client.get('/api/tennis/admin/matches/')
            self.assertEqual(ok.status_code, status.HTTP_200_OK)
            events = ok.data['data']['events']
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0]['sport'], 'Tennis')
            self.assertEqual(events[0]['status'], 'Live')
            self.assertEqual(events[1]['status'], 'Upcoming')

    @override_settings(TENNIS_DATA_API_TOKEN='')
    def test_missing_token_returns_503_cleanly(self):
        cache.clear()
        resp = self.client.get('/api/tennis/matches/')
        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertIn('TENNIS_DATA_API_TOKEN', resp.data['message'])

