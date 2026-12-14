"""Unit & API tests for Sportradar Cricket v2 integration & coin betting (mocked HTTP)."""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from apps.wallets.models import WalletTransaction
from apps.wallets.services import WalletService

User = get_user_model()

SAMPLE_LIVE_SCHEDULE = {
    'generated_at': '2026-12-14T06:55:00+00:00',
    'sport_events': [
        {
            'id': 'sr:match:76509714',
            'scheduled': '2026-12-14T03:45:00+00:00',
            'status': 'live',
            'season': {'id': 'sr:season:146098', 'name': 'ICC Cricket World Cup League 2'},
            'tournament': {'id': 'sr:tournament:38311', 'name': 'CWC League 2', 'type': 'odi'},
            'venue': {'name': 'Tribhuvan University Ground', 'city_name': 'Kirtipur'},
            'competitors': [
                {'id': 'sr:competitor:142694', 'name': 'Nepal', 'abbreviation': 'NEP', 'qualifier': 'home'},
                {'id': 'sr:competitor:142696', 'name': 'Canada', 'abbreviation': 'CAN', 'qualifier': 'away'},
            ],
        },
        {
            'id': 'sr:match:76509999',
            'scheduled': '2026-12-14T14:00:00+00:00',
            'status': 'not_started',
            'season': {'id': 'sr:season:146100', 'name': 'Big Bash League 26/27'},
            'tournament': {'id': 'sr:tournament:38400', 'name': 'Big Bash League', 'type': 't20'},
            'competitors': [
                {'id': 'sr:competitor:1', 'name': 'Sydney Sixers', 'abbreviation': 'SIX', 'qualifier': 'home'},
                {'id': 'sr:competitor:2', 'name': 'Melbourne Stars', 'abbreviation': 'STA', 'qualifier': 'away'},
            ],
        },
    ],
}

SAMPLE_SUMMARY = {
    'generated_at': '2026-12-14T06:55:00+00:00',
    'sport_event': SAMPLE_LIVE_SCHEDULE['sport_events'][0],
    'sport_event_status': {
        'match_status': 'second_innings_home_team',
        'status': 'live',
        'display_score': '21/0',
        'toss_won_by': 'sr:competitor:142694',
        'toss_decision': 'bat',
        'current_inning': 2,
        'display_overs': 4.4,
        'run_rate': 4.67,
        'required_run_rate': 3.92,
        'period_scores': [
            {
                'number': 1,
                'home_score': 0,
                'away_score': 199,
                'away_wickets': 10,
                'display_score': '199/10',
            },
            {
                'number': 2,
                'home_score': 21,
                'away_score': 0,
                'display_score': '21/0',
            },
        ],
    },
}

SAMPLE_TIMELINE = {
    'generated_at': '2026-12-14T06:55:00+00:00',
    'sport_event_status': SAMPLE_SUMMARY['sport_event_status'],
    'timeline': [
        {
            'id': 2550458318,
            'type': 'ball',
            'time': '2026-12-14T06:51:10+00:00',
            'inning': 2,
            'over_number': 5,
            'ball_number': 4,
            'display_overs': '4.4',
            'display_score': '21/0',
            'batting_params': {
                'striker': {'name': 'Bhurtel, Kushal'},
                'non_striker': {'name': 'Sheikh, Aasif'},
                'hit_to_boundary': False,
                'runs_scored': 1,
            },
            'bowling_params': {
                'extra_runs_conceded': 0,
                'bowler': {'name': 'Singh, Sukhjinder'},
            },
        }
    ],
}


@override_settings(CRICKET_DATA_API_TOKEN='test-token-value', CRICKET_DATA_CACHE_SECONDS=45)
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
        WalletService.credit_coins(
            user=self.player,
            amount=Decimal('1000.00'),
            category=WalletTransaction.Category.DEPOSIT,
            description='Test initial bankroll',
            reference_id='TEST-CRIC-INIT',
        )

    @staticmethod
    def _fake_fetch(endpoint, params=None, timeout=12):
        if endpoint == 'schedules/live/schedule.json':
            return SAMPLE_LIVE_SCHEDULE
        if endpoint.endswith('/schedule.json'):
            return {'sport_events': []}
        if endpoint.endswith('/results.json'):
            return {'results': []}
        if endpoint == 'matches/sr:match:76509714/summary.json':
            return SAMPLE_SUMMARY
        if endpoint == 'matches/sr:match:76509714/timeline.json':
            return SAMPLE_TIMELINE
        raise AssertionError(f'Unexpected endpoint: {endpoint}')

    def test_matches_feed_normalization_and_cache_reuse(self):
        with patch('apps.cricket.services.CricketDataClient.fetch_endpoint', side_effect=self._fake_fetch) as mock_fetch:
            resp1 = self.client.get('/api/cricket/matches/')
            self.assertEqual(resp1.status_code, status.HTTP_200_OK)
            data1 = resp1.data['data']
            self.assertFalse(data1['fromCache'])
            self.assertEqual(data1['counts']['live'], 1)
            self.assertEqual(data1['counts']['upcoming'], 1)
            self.assertEqual(len(data1['binaryMarkets']), 2)
            self.assertEqual(data1['binaryMarkets'][0]['sportId'], 'cricket')
            self.assertTrue(data1['binaryMarkets'][0]['inPlay'])
            self.assertEqual(data1['matches'][0]['teams'][0]['score'], '21/0 (4.4 ov)')
            self.assertEqual(data1['matches'][0]['teams'][1]['score'], '199/10')

            resp2 = self.client.get('/api/cricket/matches/')
            self.assertEqual(resp2.status_code, status.HTTP_200_OK)
            self.assertTrue(resp2.data['data']['fromCache'])
            self.assertEqual(mock_fetch.call_count, 4)

    def test_match_detail_includes_ball_by_ball_timeline_and_next_ball_market(self):
        with patch('apps.cricket.services.CricketDataClient.fetch_endpoint', side_effect=self._fake_fetch):
            resp = self.client.get('/api/cricket/matches/cric-sr:match:76509714/')
            self.assertEqual(resp.status_code, status.HTTP_200_OK)
            payload = resp.data['data']
            self.assertEqual(len(payload['timeline']), 1)
            self.assertEqual(payload['timeline'][0]['displayOvers'], '4.4')
            self.assertEqual(payload['timeline'][0]['runsScored'], 1)
            self.assertEqual(payload['nextBallMarket']['nextBallLabel'], 'Inning 2 • Ball 4.5')
            self.assertGreaterEqual(len(payload['nextBallMarket']['options']), 6)

    def test_place_team_side_and_ball_by_ball_bets_debit_wallet(self):
        self.client.force_authenticate(user=self.player)

        resp_team = self.client.post(
            '/api/cricket/bets/place/',
            {
                'match_id': 'sr:match:76509714',
                'match_name': 'Nepal vs Canada',
                'bet_category': 'TEAM_SIDE',
                'side': 'back',
                'selection': 'Nepal',
                'odds': 1.78,
                'stake': 200,
            },
            format='json',
        )
        self.assertEqual(resp_team.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp_team.data['data']['wallet_balance'], 800.0)
        self.assertEqual(resp_team.data['data']['bet']['betCategory'], 'TEAM_SIDE')

        resp_ball = self.client.post(
            '/api/cricket/bets/place/',
            {
                'match_id': 'sr:match:76509714',
                'match_name': 'Nepal vs Canada',
                'bet_category': 'BALL_BY_BALL',
                'side': 'back',
                'selection': 'FOUR',
                'over_label': 'Inning 2 • Ball 4.5',
                'odds': 4.50,
                'stake': 150,
            },
            format='json',
        )
        self.assertEqual(resp_ball.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp_ball.data['data']['wallet_balance'], 650.0)
        self.assertEqual(resp_ball.data['data']['bet']['betCategory'], 'BALL_BY_BALL')

        resp_over = self.client.post(
            '/api/cricket/bets/place/',
            {
                'match_id': 'sr:match:76509714',
                'bet_category': 'TEAM_SIDE',
                'selection': 'Canada',
                'odds': 2.22,
                'stake': 5000,
            },
            format='json',
        )
        self.assertEqual(resp_over.status_code, status.HTTP_400_BAD_REQUEST)

        resp_list = self.client.get('/api/cricket/bets/')
        self.assertEqual(resp_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(resp_list.data['data']['bets']), 2)

    def test_admin_cricket_matches_requires_admin_role(self):
        self.client.force_authenticate(user=self.player)
        forbidden = self.client.get('/api/cricket/admin/matches/')
        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        with patch('apps.cricket.services.CricketDataClient.fetch_endpoint', side_effect=self._fake_fetch):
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
