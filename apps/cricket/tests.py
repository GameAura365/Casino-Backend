"""Unit & API tests for Live Cricket Data integration (mocked upstream HTTP)."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

User = get_user_model()

SAMPLE_CURRENT_MATCHES = {
    'status': 'success',
    'info': {'hitsToday': 5, 'hitsLimit': 100, 'totalRows': 1},
    'data': [
        {
            'id': 'match-live-1',
            'name': 'Kuwait vs Namibia, 12th Match, ICC Qualifier 2026',
            'matchType': 't20',
            'status': 'Namibia opt to bat',
            'venue': 'Mulpani Cricket Ground',
            'dateTimeGMT': '2026-12-10T03:15:00',
            'teams': ['Kuwait', 'Namibia'],
            'teamInfo': [
                {'name': 'Kuwait', 'shortname': 'KUW', 'img': 'https://example.com/kuw.png'},
                {'name': 'Namibia', 'shortname': 'NAM', 'img': 'https://example.com/nam.png'},
            ],
            'score': [
                {'r': 218, 'w': 2, 'o': 30.5, 'inning': 'namibia Inning 1'},
                {'r': 44, 'w': 1, 'o': 6.2, 'inning': 'namibia Inning 2'},
            ],
            'series_id': 'ser-icc-1',
            'matchStarted': True,
            'matchEnded': False,
        }
    ],
}

SAMPLE_CRIC_SCORE = {
    'status': 'success',
    'info': {'hitsToday': 6, 'hitsLimit': 100, 'totalRows': 1},
    'data': [
        {
            'id': 'match-up-1',
            'dateTimeGMT': '2026-12-17T03:15:00',
            'matchType': 't20',
            'status': 'Match starts at Dec 17, 03:15 GMT',
            'ms': 'fixture',
            't1': 'Italy [ITA]',
            't2': 'Kuwait [KUW]',
            't1s': '',
            't2s': '',
            't1img': 'https://example.com/ita.png',
            't2img': 'https://example.com/kuw.png',
            'series': 'ICC Cricket World Cup Qualifier Play-off 2026',
        }
    ],
}


@override_settings(CRICKET_DATA_API_TOKEN='test-token-value', CRICKET_DATA_CACHE_SECONDS=120)
class CricketDataApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username='cric_admin',
            email='cric_admin@example.com',
            phone='9500000001',
            password='Password@123',
            role='ADMIN',
            is_staff=True,
        )
        self.player = User.objects.create_user(
            username='cric_player',
            email='cric_player@example.com',
            phone='9500000002',
            password='Password@123',
            role='USER',
        )

    def test_matches_feed_normalization_and_cache_reuse(self):
        def fake_fetch(endpoint, params=None, timeout=12):
            if endpoint == 'currentMatches':
                return SAMPLE_CURRENT_MATCHES
            if endpoint == 'cricScore':
                return SAMPLE_CRIC_SCORE
            raise AssertionError(f'Unexpected endpoint: {endpoint}')

        with patch('apps.cricket.services.CricketDataClient.fetch_endpoint', side_effect=fake_fetch) as mock_fetch:
            resp1 = self.client.get('/api/cricket/matches/')
            self.assertEqual(resp1.status_code, status.HTTP_200_OK)
            data1 = resp1.data['data']
            self.assertFalse(data1['fromCache'])
            self.assertEqual(data1['counts']['live'], 1)
            self.assertEqual(data1['counts']['upcoming'], 1)
            self.assertEqual(len(data1['binaryMarkets']), 2)
            self.assertEqual(data1['binaryMarkets'][0]['sportId'], 'cricket')
            self.assertTrue(data1['binaryMarkets'][0]['inPlay'])
            self.assertEqual(
                data1['matches'][0]['teams'][1]['score'],
                '218/2 (30.5 ov) & 44/1 (6.2 ov)',
            )

            # Second request serves directly from cache without hitting upstream again
            resp2 = self.client.get('/api/cricket/matches/')
            self.assertEqual(resp2.status_code, status.HTTP_200_OK)
            self.assertTrue(resp2.data['data']['fromCache'])
            self.assertEqual(mock_fetch.call_count, 2)

    def test_admin_cricket_matches_requires_admin_role(self):
        self.client.force_authenticate(user=self.player)
        forbidden = self.client.get('/api/cricket/admin/matches/')
        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        with patch(
            'apps.cricket.services.CricketDataClient.fetch_endpoint',
            side_effect=[SAMPLE_CURRENT_MATCHES, SAMPLE_CRIC_SCORE],
        ):
            ok = self.client.get('/api/cricket/admin/matches/')
            self.assertEqual(ok.status_code, status.HTTP_200_OK)
            events = ok.data['data']['events']
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0]['sport'], 'Cricket')
            self.assertEqual(events[0]['status'], 'Live')
            self.assertEqual(events[1]['status'], 'Upcoming')

    @override_settings(CRICKET_DATA_API_TOKEN='')
    def test_missing_token_returns_503_cleanly_without_secrets(self):
        cache.clear()
        resp = self.client.get('/api/cricket/matches/')
        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertIn('CRICKET_DATA_API_TOKEN', resp.data['message'])

