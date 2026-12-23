"""Tests for Cricket Database service and unconfigured Football/Tennis provider services."""
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.sports.services import (
    CricketDatabaseService,
    FootballProviderService,
    SportsProviderError,
    TennisProviderService,
)


class SportsProvidersTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()

    @override_settings(CRICKET_DATABASE_API_KEY='')
    def test_cricket_missing_api_key_returns_503(self):
        with self.assertRaises(SportsProviderError) as ctx:
            CricketDatabaseService.get_matches(refresh=True)
        self.assertEqual(ctx.exception.code, 'MISSING_CREDENTIALS')
        self.assertEqual(ctx.exception.status_code, 503)

    @override_settings(CRICKET_DATABASE_API_KEY='test-cricket-key')
    def test_cricket_matches_and_scorecard_normalized(self):
        def fake_request(path, *, params=None, require_auth=True, cache_ttl=None, refresh=False):
            if path == '/live':
                raise SportsProviderError('Paid plan required', code='PLAN_RESTRICTED', status_code=403)
            if path == '/matches':
                return {
                    'meta': {'plan': 'free'},
                    'data': [
                        {
                            'match': 'ind-vs-aus-2026',
                            'name': 'India v Australia',
                            'format': 'ODI',
                            'date': '2026-12-16',
                            'result': 'India won by 5 wickets',
                            'competition': {'competition': 'icc-odi', 'name': 'ICC Series'},
                            'teams': [
                                {'name': 'India', 'score': '250/5', 'overs': '45.2', 'won': True},
                                {'name': 'Australia', 'score': '248/10', 'overs': '50.0', 'won': False},
                            ],
                        }
                    ],
                }
            if path == '/results/yesterday':
                return {'data': {'results': []}}
            if path == '/matches/ind-vs-aus-2026':
                return {
                    'meta': {'plan': 'free'},
                    'data': {
                        'match': 'ind-vs-aus-2026',
                        'format': 'ODI',
                        'result': 'India won by 5 wickets',
                        'teams': [
                            {'name': 'India', 'won': True},
                            {'name': 'Australia', 'won': False},
                        ],
                    },
                }
            if path == '/matches/ind-vs-aus-2026/scorecard':
                return {'data': {'innings': [{'team': 'India', 'runs': 250, 'wickets': 5, 'overs': '45.2'}]}}
            if path == '/matches/ind-vs-aus-2026/deliveries':
                return {'data': {'players': {}, 'deliveries': []}, 'meta': {'plan': 'free'}}
            return {'data': {}}

        with patch.object(CricketDatabaseService, '_request_raw', side_effect=fake_request):
            feed = CricketDatabaseService.get_matches(refresh=True)
            self.assertTrue(feed['providerAvailable'])
            self.assertEqual(feed['providerName'], 'Cricket Database')
            self.assertEqual(len(feed['matches']), 1)
            self.assertEqual(feed['matches'][0]['eventId'], 'ind-vs-aus-2026')
            self.assertEqual(feed['matches'][0]['status'], 'completed')

            detail = CricketDatabaseService.get_match_detail('ind-vs-aus-2026', refresh=True)
            self.assertEqual(detail['eventName'], 'India v Australia')
            self.assertEqual(detail['scorecard']['innings'][0]['runs'], 250)

            settlement = CricketDatabaseService.get_match_result_for_settlement('ind-vs-aus-2026')
            self.assertEqual(settlement['winnerName'], 'India')
            self.assertFalse(settlement['isVoid'])

    @override_settings(BETFAIR_VENDOR_ENABLED=False)
    def test_football_and_tennis_return_clean_unavailable_without_fake_data(self):
        self.assertFalse(FootballProviderService.is_configured())
        self.assertFalse(TennisProviderService.is_configured())

        fb = FootballProviderService.get_matches()
        self.assertEqual(fb['sport'], 'football')
        self.assertFalse(fb['providerAvailable'])
        self.assertEqual(fb['matches'], [])

        tn = TennisProviderService.get_matches()
        self.assertEqual(tn['sport'], 'tennis')
        self.assertFalse(tn['providerAvailable'])
        self.assertEqual(tn['matches'], [])

        res_fb = self.client.get('/api/sports/football/')
        self.assertEqual(res_fb.status_code, 200)
        self.assertEqual(res_fb.json()['data']['matches'], [])

        res_tn = self.client.get('/api/sports/tennis/')
        self.assertEqual(res_tn.status_code, 200)
        self.assertEqual(res_tn.json()['data']['matches'], [])

