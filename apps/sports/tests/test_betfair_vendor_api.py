"""Tests for all 12 Betfair Vendor API endpoints, Racing (Horse/Greyhound), and Bet Settlement."""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from apps.sports.models import SportsBet
from apps.sports.services.betfair_vendor_client import BetfairVendorClient, BetfairVendorError
from apps.wallets.models import WalletTransaction
from apps.wallets.services import WalletService

User = get_user_model()


def _mock_vendor_dispatch(endpoint: str, params=None, cache_ttl=None, refresh=False, **kwargs):
    ep = endpoint.lstrip('/')
    params = params or {}

    if ep == 'eventList':
        return {
            'message': 'fetch Data Successfully',
            'code': 0,
            'error': False,
            'data': [
                {'eventType': {'id': '1', 'name': 'Soccer'}, 'marketCount': 19748},
                {'eventType': {'id': '2', 'name': 'Tennis'}, 'marketCount': 320},
                {'eventType': {'id': '4', 'name': 'Cricket'}, 'marketCount': 410},
                {'eventType': {'id': '7', 'name': 'Horse Racing'}, 'marketCount': 120},
                {'eventType': {'id': '4339', 'name': 'Greyhound Racing'}, 'marketCount': 95},
            ],
        }
    if ep == 'seriesList':
        sport_id = params.get('sportId')
        if sport_id == '4':
            return [{'competition': {'id': '12267948', 'name': 'The Hundred'}, 'competitionRegion': 'GBR', 'marketCount': 5}]
        if sport_id == '1':
            return [{'competition': {'id': '10932509', 'name': 'English Premier League'}, 'competitionRegion': 'GBR', 'marketCount': 12}]
        return [{'competition': {'id': '2001', 'name': 'ATP Masters'}, 'competitionRegion': 'INTL', 'marketCount': 4}]
    if ep == 'matchList':
        sport_id = params.get('sportId')
        if sport_id == '4':
            return [
                {
                    'event': {
                        'id': '35864644',
                        'name': 'Southern Brave v MI London',
                        'countryCode': 'GB',
                        'timezone': 'GMT',
                        'openDate': '2026-07-27T17:30:00.000Z',
                    },
                    'isPremiumActive': '1',
                    'marketCount': 17,
                }
            ]
        return [
            {
                'event': {
                    'id': '99001',
                    'name': 'Arsenal v Chelsea',
                    'countryCode': 'GB',
                    'timezone': 'GMT',
                    'openDate': '2026-07-27T18:00:00.000Z',
                },
                'marketCount': 10,
            }
        ]
    if ep == 'marketList':
        return [
            {
                'marketId': '1.260411867',
                'competition': {'id': '12267948', 'name': 'The Hundred'},
                'provider': 'BETFAIR',
                'event': {'id': '35864644', 'name': 'Southern Brave v MI London', 'countryCode': 'GB', 'timezone': 'GMT', 'openDate': '2026-07-27T17:30:00.000Z'},
                'eventType': {'id': '4', 'name': 'Cricket'},
                'marketName': 'Match Odds',
                'runners': [
                    {'selectionId': 26354926, 'runnerName': 'Southern Brave', 'handicap': 0, 'sortPriority': 1},
                    {'selectionId': 96467246, 'runnerName': 'MI London', 'handicap': 0, 'sortPriority': 2},
                ],
                'totalMatched': 17710.17,
                'marketStartTime': '2026-07-27T17:30:00.000Z',
            }
        ]
    if ep == 'betfairOdds':
        return {
            'status': True,
            'data': [
                {
                    'marketId': '1.260411867',
                    'status': 'OPEN',
                    'inplay': True,
                    'totalMatched': 51.27,
                    'totalAvailable': 67556.86,
                    'runners': [
                        {
                            'selectionId': 26354926,
                            'status': 'ACTIVE',
                            'lastPriceTraded': 2.38,
                            'totalMatched': 100.0,
                            'ex': {
                                'availableToBack': [{'price': 2.4, 'size': 169.98}],
                                'availableToLay': [{'price': 2.44, 'size': 1129.87}],
                            },
                        },
                        {
                            'selectionId': 96467246,
                            'status': 'ACTIVE',
                            'lastPriceTraded': 1.77,
                            'totalMatched': 51.27,
                            'ex': {
                                'availableToBack': [{'price': 1.74, 'size': 1584.42}],
                                'availableToLay': [{'price': 1.77, 'size': 503.24}],
                            },
                        },
                    ],
                }
            ],
        }
    if ep == 'bookmakerFancy':
        return {
            'success': True,
            'msg': 'Success',
            'status': 200,
            'data': [
                {
                    'success': True,
                    'data': [
                        {
                            'gmid': 749935268,
                            'mid': 7768752214188,
                            'mname': 'Bookmaker',
                            'gtype': 'match1',
                            'status': 'OPEN',
                            'min': 100,
                            'max': 50000,
                            'section': [
                                {
                                    'sid': 1,
                                    'gstatus': 'ACTIVE',
                                    'nat': 'Southern Brave',
                                    'odds': [
                                        {'odds': 129, 'otype': 'back', 'oname': 'back1', 'size': 10000},
                                        {'odds': 136, 'otype': 'lay', 'oname': 'lay1', 'size': 10000},
                                    ],
                                }
                            ],
                        },
                        {
                            'gmid': 749935268,
                            'mid': 338396648069,
                            'mname': 'Normal',
                            'gtype': 'fancy',
                            'status': 'OPEN',
                            'min': 100,
                            'max': 25000,
                            'section': [
                                {
                                    'sid': 1,
                                    'gstatus': 'ACTIVE',
                                    'nat': '1 to 25 Balls runs SB(SB vs MIL)adv',
                                    'odds': [
                                        {'odds': 39, 'otype': 'back', 'oname': 'back1', 'size': 100},
                                        {'odds': 37, 'otype': 'lay', 'oname': 'lay1', 'size': 100},
                                    ],
                                }
                            ],
                        },
                    ],
                }
            ],
        }
    if ep == 'betfairResults':
        return [
            {
                'marketId': '1.260411867',
                'status': True,
                'eventId': '35864644',
                'marketType': 'Match Odds',
                'winnerSelectionId': '26354926',
                'isRefund': False,
                'sport': 'Cricket',
            }
        ]
    if ep in ('fancyResult', 'fancyResultData'):
        return [
            {
                '_id': '69089e6817ea354905e52355',
                'eventId': '35864644',
                'selectionId': '1',
                'decisionRun': 42,
                'fancyName': '1 to 25 Balls runs SB(SB vs MIL)adv',
                'fancyType': 'api',
                'isCancel': False,
                'isDeclare': True,
                'marketId': '338396648069',
                'status': 'declared',
            }
        ]
    if ep == 'racingSeriesList':
        return [{'competition': {'id': '50273729', 'name': 'US-Presque Isle Downs'}, 'competitionRegion': 'US', 'marketCount': 8}]
    if ep == 'racingMatchList':
        return [
            {
                'event': {
                    'id': '35898014',
                    'name': 'Presque Isle Downs (US) 4th Aug',
                    'countryCode': 'US',
                    'timezone': 'US/Eastern',
                    'venue': 'Presque Isle Downs',
                    'openDate': '2026-08-04T23:30:00.000Z',
                },
                'marketCount': 8,
            }
        ]
    if ep == 'racingMarketList':
        return [
            {
                'marketId': '1.260721588',
                'competition': {'id': '50273729', 'name': 'US-Presque Isle Downs'},
                'provider': 'BETFAIR',
                'event': {'id': '35898014', 'name': 'Presque Isle Downs (US) 4th Aug', 'venue': 'Presque Isle Downs', 'openDate': '2026-08-04T19:30:00.000Z'},
                'eventType': {'id': '7', 'name': 'Horse Racing'},
                'marketName': 'R1 6f Mdn',
                'runners': [
                    {
                        'selectionId': 6342579,
                        'runnerName': 'Voodoo',
                        'handicap': 0,
                        'sortPriority': 1,
                        'metadata': {
                            'CLOTH_NUMBER_ALPHA': '1',
                            'STALL_DRAW': '1',
                            'JOCKEY_NAME': 'Hector Rafael Diaz, Jr.',
                            'TRAINER_NAME': 'Timothy E. Hamm',
                            'AGE': '3',
                            'WEIGHT_VALUE': '120.0',
                            'WEIGHT_UNITS': 'pounds',
                            'FORM': '46',
                            'SIRE_NAME': 'Peace and Justice',
                        },
                    }
                ],
                'totalMatched': 0,
                'marketStartTime': '2026-08-04T19:30:00.000Z',
            }
        ]
    if ep == 'betfairRacingOdds':
        return {
            'status': True,
            'data': [
                {
                    'marketId': '1.260721588',
                    'status': 'OPEN',
                    'inplay': False,
                    'numberOfWinners': 1,
                    'numberOfRunners': 6,
                    'runners': [
                        {
                            'selectionId': 6342579,
                            'status': 'ACTIVE',
                            'adjustmentFactor': 9.624,
                            'ex': {
                                'availableToBack': [{'price': 4.2, 'size': 8}],
                                'availableToLay': [],
                            },
                        }
                    ],
                }
            ],
        }
    return []


@override_settings(BETFAIR_VENDOR_ENABLED=True, SPORTS_CRICKET_PROVIDER='betfair_vendor')
class BetfairVendorDocumentIntegrationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.player = User.objects.create_user(
            username='bf_player',
            email='bf_player@example.com',
            phone='9611111111',
            password='Password@123',
            role='USER',
        )
        WalletService.credit_coins(
            self.player,
            Decimal('1000.00'),
            category=WalletTransaction.Category.DEPOSIT,
            description='Seed bankroll',
        )

    def test_all_12_vendor_proxy_endpoints(self):
        with patch.object(BetfairVendorClient, '_request_json', side_effect=_mock_vendor_dispatch):
            checks = [
                ('/api/sports/vendor/events/', 'sports'),
                ('/api/sports/vendor/series/?sportId=4', 'series'),
                ('/api/sports/vendor/matches/?sportId=4&competitionId=12267948', 'matches'),
                ('/api/sports/vendor/markets/?eventId=35864644', 'markets'),
                ('/api/sports/vendor/odds/?marketIds=1.260411867', 'odds'),
                ('/api/sports/vendor/bookmaker-fancy/?eventId=35864644', 'bookmaker'),
                ('/api/sports/vendor/results/?marketIds=1.260411867', 'results'),
                ('/api/sports/vendor/fancy-result/?eventId=35864644', 'fancyResults'),
                ('/api/sports/vendor/racing/series/?sportId=7', 'series'),
                ('/api/sports/vendor/racing/matches/?sportId=7&competitionId=50273729', 'matches'),
                ('/api/sports/vendor/racing/markets/?eventId=35898014', 'markets'),
                ('/api/sports/vendor/racing/odds/?marketId=1.260721588', 'odds'),
            ]
            for url, expected_key in checks:
                res = self.client.get(url)
                self.assertEqual(res.status_code, status.HTTP_200_OK, f'Failed on {url}')
                self.assertTrue(res.data['success'])
                self.assertIn(expected_key, res.data['data'])

    def test_cricket_football_tennis_and_horse_racing_feeds_and_details(self):
        with patch.object(BetfairVendorClient, '_request_json', side_effect=_mock_vendor_dispatch):
            # Cricket feed + detail (with bookmaker & fancy)
            cr = self.client.get('/api/sports/cricket/')
            self.assertEqual(cr.status_code, 200)
            cr_match = cr.data['data']['matches'][0]
            self.assertEqual(cr_match['eventId'], '35864644')
            self.assertEqual(cr_match['status'], 'completed')
            self.assertEqual(cr_match['result'], 'Winner: Southern Brave')
            self.assertIsNotNone(cr_match['inlineOdds'])
            self.assertEqual(cr_match['inlineOdds']['slots']['1']['back']['price'], 2.4)
            self.assertEqual(cr_match['inlineOdds']['slots']['2']['back']['price'], 1.74)

            cr_det = self.client.get('/api/sports/cricket/35864644/')
            self.assertEqual(cr_det.status_code, 200)
            self.assertEqual(cr_det.data['data']['markets'][0]['runners'][0]['availableToBack'][0]['price'], 2.4)
            self.assertEqual(len(cr_det.data['data']['bookmaker']), 1)
            self.assertEqual(len(cr_det.data['data']['fancy']), 1)

            # Football & Tennis
            fb = self.client.get('/api/sports/football/')
            self.assertEqual(fb.status_code, 200)
            self.assertTrue(fb.data['data']['providerAvailable'])

            tn = self.client.get('/api/sports/tennis/')
            self.assertEqual(tn.status_code, 200)
            self.assertTrue(tn.data['data']['providerAvailable'])

            # Horse Racing feed + detail with runner metadata & racing odds
            hr = self.client.get('/api/sports/horse-racing/')
            self.assertEqual(hr.status_code, 200)
            self.assertEqual(hr.data['data']['matches'][0]['eventId'], '35898014')

            hr_det = self.client.get('/api/sports/horse-racing/35898014/')
            self.assertEqual(hr_det.status_code, 200)
            runner = hr_det.data['data']['markets'][0]['runners'][0]
            self.assertEqual(runner['metadata']['jockey'], 'Hector Rafael Diaz, Jr.')
            self.assertEqual(runner['availableToBack'][0]['price'], 4.2)

    def test_betfair_match_odds_and_fancy_auto_settlement_credits_wallet(self):
        self.client.force_authenticate(user=self.player)
        place = self.client.post(
            '/api/sports/bets/place/',
            {
                'bets': [
                    {
                        'sport': 'cricket',
                        'eventId': '35864644',
                        'eventName': 'Southern Brave v MI London',
                        'marketId': '1.260411867',
                        'marketName': 'Match Odds',
                        'marketType': 'MATCH_ODDS',
                        'selectionId': '26354926',
                        'runnerName': 'Southern Brave',
                        'betSide': 'BACK',
                        'odds': 2.40,
                        'stake': 100,
                    },
                    {
                        'sport': 'cricket',
                        'eventId': '35864644',
                        'eventName': 'Southern Brave v MI London',
                        'marketId': '338396648069',
                        'marketName': 'Fancy',
                        'marketType': 'FANCY',
                        'selectionId': '1',
                        'runnerName': '1 to 25 Balls runs SB(SB vs MIL)adv',
                        'betSide': 'BACK',
                        'odds': 2.00,
                        'lineValue': 39,
                        'stake': 50,
                    },
                ]
            },
            format='json',
        )
        self.assertEqual(place.status_code, status.HTTP_201_CREATED)
        # 1000 - 100 - 50 = 850.00
        self.assertEqual(place.data['data']['wallet']['available_coins'], 850.0)

        with patch.object(BetfairVendorClient, '_request_json', side_effect=_mock_vendor_dispatch):
            settle = self.client.post('/api/sports/bets/settle/', {}, format='json')
            self.assertEqual(settle.status_code, status.HTTP_200_OK)
            self.assertEqual(settle.data['data']['settledCount'], 2)
            # 850 + (100 * 2.40 = 240) + (50 * 2.00 = 100) = 1190.00
            self.assertEqual(settle.data['data']['wallet']['available_coins'], 1190.0)

        self.assertEqual(SportsBet.objects.filter(user=self.player, status=SportsBet.BetStatus.WON).count(), 2)

    def test_ip_whitelist_error_returns_clean_503(self):
        with patch.object(
            BetfairVendorClient,
            '_request_json',
            side_effect=BetfairVendorError(
                'Your ip (122.177.245.148) is not whitelisted',
                code='IP_NOT_WHITELISTED',
                status_code=503,
            ),
        ):
            res = self.client.get('/api/sports/vendor/events/')
            self.assertEqual(res.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
            self.assertEqual(res.data['errors']['code'], 'IP_NOT_WHITELISTED')

    @override_settings(BETFAIR_FANCY_RESULT_URL='http://172.105.54.97:7010/api/new/fancyResultData')
    def test_new_fancy_result_data_endpoint_integration(self):
        from apps.sports.services.betfair_vendor_client import (
            _IPv4HTTPConnection,
            _VendorConnectionPool,
        )

        # HTTP pool connection selects HTTPConnection rather than TLS HTTPSConnection
        conn = _VendorConnectionPool._new_connection('http', '172.105.54.97', 7010, 10, True)
        self.assertIsInstance(conn, _IPv4HTTPConnection)
        conn.close()

        captured = {}

        def fake_pool_request(url, *, headers, timeout, force_ipv4):
            captured['url'] = url
            import json as _json

            payload = [
                {
                    '_id': 'fr-1',
                    'eventId': '36454272',
                    'marketId': '9001',
                    'sid': '77',
                    'nat': '10 Over Runs AS(AS vs ST)',
                    'gtype': 'fancy',
                    'result': 84,
                    'status': 'declared',
                }
            ]
            return 200, _json.dumps(payload).encode('utf-8')

        with patch(
            'apps.sports.services.betfair_vendor_client._VENDOR_POOL.request',
            side_effect=fake_pool_request,
        ):
            res = self.client.get('/api/sports/vendor/fancy-result/?eventid=36454272')
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            self.assertEqual(
                captured['url'],
                'http://172.105.54.97:7010/api/new/fancyResultData?eventid=36454272',
            )
            fancy_list = res.data['data']['fancyResults']
            self.assertEqual(len(fancy_list), 1)
            self.assertEqual(fancy_list[0]['selectionId'], '77')
            self.assertEqual(fancy_list[0]['fancyName'], '10 Over Runs AS(AS vs ST)')
            self.assertEqual(fancy_list[0]['decisionRun'], 84)
            self.assertTrue(fancy_list[0]['isDeclare'])

    def test_match_ordering_today_live_then_upcoming_then_completed_and_winner_moves_to_completed(self):
        from datetime import datetime, timedelta, timezone as dt_timezone

        now = datetime.now(dt_timezone.utc)
        live_iso = (now - timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M:%SZ')
        settled_today_iso = (now - timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M:%SZ')
        upcoming_iso = (now + timedelta(hours=3)).strftime('%Y-%m-%dT%H:%M:%SZ')
        old_iso = (now - timedelta(days=12)).strftime('%Y-%m-%dT%H:%M:%SZ')

        def ordering_dispatch(endpoint: str, params=None, cache_ttl=None, refresh=False, **kwargs):
            ep = endpoint.lstrip('/')
            params = params or {}
            if ep == 'eventList':
                return [{'eventType': {'id': '4', 'name': 'Cricket'}, 'marketCount': 10}]
            if ep == 'seriesList':
                return [{'competition': {'id': '12267948', 'name': 'Test Cup'}, 'competitionRegion': 'INTL', 'marketCount': 4}]
            if ep == 'matchList':
                return [
                    {'event': {'id': 'ev-old', 'name': 'Old Outright 12 Days', 'openDate': old_iso}, 'marketCount': 2},
                    {'event': {'id': 'ev-up', 'name': 'Upcoming Match', 'openDate': upcoming_iso}, 'marketCount': 2},
                    {'event': {'id': 'ev-won', 'name': 'Today Settled Winner', 'openDate': settled_today_iso}, 'marketCount': 2},
                    {'event': {'id': 'ev-live', 'name': 'Today Live Ongoing', 'openDate': live_iso}, 'marketCount': 2},
                ]
            if ep == 'marketList':
                eid = params.get('eventId')
                return [{
                    'marketId': f'1.{eid}',
                    'event': {'id': eid, 'name': f'Match {eid}', 'openDate': live_iso},
                    'marketName': 'Match Odds',
                    'runners': [
                        {'selectionId': 101, 'runnerName': 'Team Alpha', 'sortPriority': 1},
                        {'selectionId': 102, 'runnerName': 'Team Beta', 'sortPriority': 2},
                    ],
                }]
            if ep == 'betfairOdds':
                mids = [x for x in str(params.get('marketIds') or '').split(',') if x]
                return [
                    {
                        'marketId': mid,
                        'status': 'OPEN',
                        # Stale outright also claims inplay=True; age > 12h must still classify completed.
                        'inplay': mid in ('1.ev-live', '1.ev-old'),
                        'runners': [
                            {'selectionId': 101, 'status': 'ACTIVE', 'ex': {'availableToBack': [{'price': 1.8, 'size': 50}], 'availableToLay': [{'price': 1.85, 'size': 50}]}},
                            {'selectionId': 102, 'status': 'ACTIVE', 'ex': {'availableToBack': [{'price': 2.1, 'size': 50}], 'availableToLay': [{'price': 2.2, 'size': 50}]}},
                        ],
                    }
                    for mid in mids
                ]
            if ep == 'betfairResults':
                return [
                    {
                        'marketId': '1.ev-won',
                        'eventId': 'ev-won',
                        'marketType': 'Match Odds',
                        'winnerSelectionId': '101',
                        'status': True,
                        'isRefund': False,
                        'sport': 'Cricket',
                    }
                ]
            return []

        with patch.object(BetfairVendorClient, '_request_json', side_effect=ordering_dispatch):
            all_res = self.client.get('/api/sports/cricket/?refresh=1')
            self.assertEqual(all_res.status_code, 200)
            all_matches = all_res.data['data']['matches']
            self.assertEqual(
                [m['eventId'] for m in all_matches],
                ['ev-live', 'ev-up', 'ev-won', 'ev-old'],
            )
            self.assertEqual(
                [m['status'] for m in all_matches],
                ['live', 'upcoming', 'completed', 'completed'],
            )
            self.assertEqual(all_matches[2]['result'], 'Winner: Team Alpha')

            live_res = self.client.get('/api/sports/cricket/?status=live&refresh=1')
            self.assertEqual([m['eventId'] for m in live_res.data['data']['matches']], ['ev-live'])

            comp_res = self.client.get('/api/sports/cricket/?status=completed&refresh=1')
            self.assertEqual(
                [m['eventId'] for m in comp_res.data['data']['matches']],
                ['ev-won', 'ev-old'],
            )

    def test_admin_match_visibility_toggle_hides_disabled_match_from_user_panel(self):
        admin_user = User.objects.create_user(
            username='bf_admin',
            email='bf_admin@example.com',
            phone='9622222222',
            password='Password@123',
            role='ADMIN',
        )

        with patch.object(BetfairVendorClient, '_request_json', side_effect=_mock_vendor_dispatch):
            # Regular user cannot access admin match toggle endpoints
            self.client.force_authenticate(user=self.player)
            forbidden = self.client.get('/api/sports/admin/matches/cricket/?status=all')
            self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)

            # Default state: all matches enabled and visible on User Panel
            user_feed = self.client.get('/api/sports/cricket/')
            self.assertEqual(user_feed.status_code, 200)
            self.assertEqual(len(user_feed.data['data']['matches']), 1)
            self.assertTrue(user_feed.data['data']['matches'][0]['isEnabled'])

            # Admin views matches and disables event '35864644'
            self.client.force_authenticate(user=admin_user)
            adm_list = self.client.get('/api/sports/admin/matches/cricket/?status=all')
            self.assertEqual(adm_list.status_code, 200)
            self.assertEqual(adm_list.data['data']['enabledCount'], 1)
            self.assertEqual(adm_list.data['data']['disabledCount'], 0)

            dis_res = self.client.post(
                '/api/sports/admin/matches/35864644/visibility/',
                {
                    'sport': 'cricket',
                    'matchName': 'Southern Brave v MI London',
                    'isEnabled': False,
                },
                format='json',
            )
            self.assertEqual(dis_res.status_code, 200)
            self.assertFalse(dis_res.data['data']['isEnabled'])

            # Admin list still shows disabled match with isEnabled=False
            adm_after = self.client.get('/api/sports/admin/matches/cricket/?status=all')
            self.assertEqual(adm_after.status_code, 200)
            self.assertEqual(adm_after.data['data']['disabledCount'], 1)
            self.assertFalse(adm_after.data['data']['matches'][0]['isEnabled'])

            # User Panel immediately hides the disabled match (no cached stale match)
            self.client.force_authenticate(user=self.player)
            user_after = self.client.get('/api/sports/cricket/')
            self.assertEqual(user_after.status_code, 200)
            self.assertEqual(len(user_after.data['data']['matches']), 0)

            # Detail & betting also block disabled match cleanly
            det_blocked = self.client.get('/api/sports/cricket/35864644/')
            self.assertEqual(det_blocked.status_code, status.HTTP_403_FORBIDDEN)
            bet_blocked = self.client.post(
                '/api/sports/bets/place/',
                {
                    'bets': [
                        {
                            'sport': 'cricket',
                            'eventId': '35864644',
                            'eventName': 'Southern Brave v MI London',
                            'marketId': '1.260411867',
                            'marketName': 'Match Odds',
                            'marketType': 'MATCH_ODDS',
                            'selectionId': '26354926',
                            'runnerName': 'Southern Brave',
                            'betSide': 'BACK',
                            'odds': 2.4,
                            'stake': 100,
                        }
                    ]
                },
                format='json',
            )
            self.assertEqual(bet_blocked.status_code, status.HTTP_403_FORBIDDEN)

            # Admin re-enables match -> visible on User Panel again
            self.client.force_authenticate(user=admin_user)
            en_res = self.client.post(
                '/api/sports/admin/matches/35864644/visibility/',
                {'sport': 'cricket', 'isEnabled': True},
                format='json',
            )
            self.assertEqual(en_res.status_code, 200)
            self.assertTrue(en_res.data['data']['isEnabled'])

            user_restored = self.client.get('/api/sports/cricket/')
            self.assertEqual(user_restored.status_code, 200)
            self.assertEqual(len(user_restored.data['data']['matches']), 1)
            self.assertTrue(user_restored.data['data']['matches'][0]['isEnabled'])

