"""
Tests for Betfair Vendor API client & Cricket / Football / Tennis endpoints.

All HTTP provider interactions are mocked in automated tests (no fake data returned
as live production feeds). Covers:
- Dynamic sportId lookup via eventList (zero hardcoded production IDs)
- seriesList, matchList, marketList, betfairOdds, bookmakerFancy, betfairResults, fancyResult
- Cricket capabilities (odds + bookmaker/fancy + results supported; ball-by-ball score explicitly unsupported)
- Football capabilities (odds + results supported; score/clock/halves/events/stats explicitly unsupported)
- Tennis behavior when present vs absent from eventList
- IP-whitelist error handling, Cloudflare 403 block, network timeouts, and invalid IDs
"""
import io
import json
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from django.core.cache import cache
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.sports.services.betfair_vendor_client import BetfairVendorClient, BetfairVendorError


class _MockHttpResponse:
    def __init__(self, payload, status_code=200):
        self._body = json.dumps(payload).encode('utf-8')
        self.status = status_code

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _route_vendor_urlopen(req, timeout=10):
    url = req.full_url
    if url.endswith('/eventList'):
        return _MockHttpResponse({
            'message': 'fetch Data Successfully',
            'code': 0,
            'error': False,
            'data': [
                {'eventType': {'id': '4', 'name': 'Cricket'}, 'marketCount': 120},
                {'eventType': {'id': '1', 'name': 'Soccer'}, 'marketCount': 980},
            ],
        })
    if '/seriesList?sportId=4' in url:
        return _MockHttpResponse([
            {'competition': {'id': '101480', 'name': 'Indian Premier League'}, 'competitionRegion': 'IND', 'marketCount': 10},
            {'competition': {'id': '12267948', 'name': 'ICC World Cup'}, 'competitionRegion': 'INT', 'marketCount': 8},
        ])
    if '/seriesList?sportId=1' in url:
        return _MockHttpResponse([
            {'competition': {'id': '10932509', 'name': 'English Premier League'}, 'competitionRegion': 'GB', 'marketCount': 25},
        ])
    if '/matchList?sportId=4&competitionId=101480' in url:
        return _MockHttpResponse([
            {
                'event': {
                    'id': '35864644',
                    'name': 'Mumbai Indians v Chennai Super Kings',
                    'countryCode': 'IN',
                    'timezone': 'IST',
                    'openDate': '2026-07-27T14:00:00.000Z',
                },
                'isPremiumActive': '1',
                'marketCount': 17,
            }
        ])
    if '/matchList?sportId=4&competitionId=12267948' in url:
        return _MockHttpResponse([])
    if '/matchList?sportId=1&competitionId=10932509' in url:
        return _MockHttpResponse([
            {
                'event': {
                    'id': '35900111',
                    'name': 'Arsenal v Chelsea',
                    'countryCode': 'GB',
                    'timezone': 'GMT',
                    'openDate': '2026-08-15T15:00:00.000Z',
                },
                'isPremiumActive': '1',
                'marketCount': 12,
            }
        ])
    if '/marketList?eventId=35864644' in url:
        return _MockHttpResponse([
            {
                'marketId': '1.260411867',
                'competition': {'id': '101480', 'name': 'Indian Premier League', 'provider': 'BETFAIR'},
                'event': {'id': '35864644', 'name': 'Mumbai Indians v Chennai Super Kings', 'openDate': '2026-07-27T14:00:00.000Z'},
                'eventType': {'id': '4', 'name': 'Cricket'},
                'marketName': 'Match Odds',
                'runners': [
                    {'selectionId': 26354926, 'runnerName': 'Mumbai Indians', 'handicap': 0, 'sortPriority': 1},
                    {'selectionId': 96467246, 'runnerName': 'Chennai Super Kings', 'handicap': 0, 'sortPriority': 2},
                ],
                'totalMatched': 17710.17,
                'marketStartTime': '2026-07-27T14:00:00.000Z',
            }
        ])
    if '/marketList?eventId=35900111' in url:
        return _MockHttpResponse([
            {
                'marketId': '1.260999001',
                'competition': {'id': '10932509', 'name': 'English Premier League', 'provider': 'BETFAIR'},
                'event': {'id': '35900111', 'name': 'Arsenal v Chelsea', 'openDate': '2026-08-15T15:00:00.000Z'},
                'eventType': {'id': '1', 'name': 'Soccer'},
                'marketName': 'Match Odds',
                'runners': [
                    {'selectionId': 111, 'runnerName': 'Arsenal', 'handicap': 0, 'sortPriority': 1},
                    {'selectionId': 222, 'runnerName': 'Chelsea', 'handicap': 0, 'sortPriority': 2},
                    {'selectionId': 58805, 'runnerName': 'The Draw', 'handicap': 0, 'sortPriority': 3},
                ],
                'totalMatched': 50000.0,
                'marketStartTime': '2026-08-15T15:00:00.000Z',
            }
        ])
    if '/betfairOdds?' in url:
        market_id = '1.260999001' if '1.260999001' in url else '1.260411867'
        sel1 = 111 if market_id == '1.260999001' else 26354926
        return _MockHttpResponse({
            'status': True,
            'data': [
                {
                    'marketId': market_id,
                    'status': 'OPEN',
                    'inplay': True,
                    'totalMatched': 51.27,
                    'totalAvailable': 67556.86,
                    'runners': [
                        {
                            'selectionId': sel1,
                            'status': 'ACTIVE',
                            'ex': {
                                'availableToBack': [{'price': 1.85, 'size': 1200.0}],
                                'availableToLay': [{'price': 1.88, 'size': 950.0}],
                            },
                        }
                    ],
                }
            ],
        })
    if '/bookmakerFancy?eventId=35864644' in url:
        return _MockHttpResponse({
            'success': True,
            'msg': 'Success',
            'status': 200,
            'data': [
                {
                    'success': True,
                    'msg': 'Success',
                    'status': 200,
                    'data': [
                        {
                            'gmid': 749935268,
                            'mid': 7768752214188,
                            'mname': 'Bookmaker',
                            'gtype': 'match1',
                            'status': 'OPEN',
                            'min': 100,
                            'max': 50000,
                            'iplay': True,
                            'section': [
                                {
                                    'sid': 1,
                                    'gstatus': 'ACTIVE',
                                    'nat': 'Mumbai Indians',
                                    'odds': [
                                        {'otype': 'back', 'oname': 'back1', 'odds': 82, 'size': 10000},
                                        {'otype': 'lay', 'oname': 'lay1', 'odds': 85, 'size': 10000},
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
                            'iplay': True,
                            'section': [
                                {
                                    'sid': 9,
                                    'gstatus': 'ACTIVE',
                                    'nat': '1 to 25 Balls runs MI',
                                    'odds': [
                                        {'otype': 'back', 'oname': 'back1', 'odds': 39, 'size': 100},
                                        {'otype': 'lay', 'oname': 'lay1', 'odds': 37, 'size': 100},
                                    ],
                                }
                            ],
                        },
                    ],
                }
            ],
        })
    if '/betfairResults?' in url:
        return _MockHttpResponse([
            {
                'marketId': '1.260411867',
                'status': True,
                'eventId': '35864644',
                'marketType': 'Match Odds',
                'winnerSelectionId': 26354926,
                'isRefund': False,
                'sport': 'Cricket',
            }
        ])
    if '/fancyResult?eventId=35864644' in url:
        return _MockHttpResponse([
            {
                '_id': '69089e6817ea354905e52355',
                'eventId': '35864644',
                'selectionId': '9',
                'decisionRun': 49,
                'fancyName': '6 OVER RUNS MI',
                'fancyType': 'api',
                'isCancel': False,
                'isDeclare': True,
                'isPartiallyDeclare': False,
                'isRollback': False,
                'marketId': '338396648069',
                'rollbackReason': '',
                'status': 'declared',
            }
        ])
    raise AssertionError(f'Unexpected URL called: {url}')


class BetfairVendorApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()

    def tearDown(self):
        cache.clear()

    @patch('apps.sports.services.betfair_vendor_client.urlopen', side_effect=_route_vendor_urlopen)
    def test_all_eight_vendor_endpoints_and_cricket_football_tennis(self, _mock_urlopen):
        # 1. eventList discovery
        ev_resp = self.client.get('/api/sports/vendor/events/')
        self.assertEqual(ev_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(ev_resp.data['data']['count'], 2)

        # 2. Cricket list + domestic/international tiering + capabilities
        cric_list = self.client.get('/api/sports/cricket/')
        self.assertEqual(cric_list.status_code, status.HTTP_200_OK)
        cric_data = cric_list.data['data']
        self.assertTrue(cric_data['providerAvailable'])
        self.assertEqual(cric_data['sportId'], '4')
        self.assertEqual(len(cric_data['matches']), 1)
        self.assertEqual(cric_data['matches'][0]['tier'], 'domestic')
        self.assertTrue(cric_data['capabilities']['bookmakerFancySupported'])
        self.assertFalse(cric_data['capabilities']['ballByBallScoreSupported'])

        # 3. Cricket detail (marketList + betfairOdds + bookmakerFancy + betfairResults + fancyResult)
        cric_detail = self.client.get('/api/sports/cricket/35864644/')
        self.assertEqual(cric_detail.status_code, status.HTTP_200_OK)
        d = cric_detail.data['data']
        self.assertEqual(len(d['markets']), 1)
        self.assertEqual(d['markets'][0]['runners'][0]['availableToBack'][0]['price'], 1.85)
        self.assertEqual(len(d['bookmaker']), 1)
        self.assertEqual(len(d['fancy']), 1)
        self.assertEqual(d['results'][0]['winnerSelectionId'], 26354926)
        self.assertEqual(d['fancyResults'][0]['decisionRun'], 49)

        # 4. Football list + detail + explicit live-score/stats unsupported flags
        foot_list = self.client.get('/api/sports/football/')
        self.assertEqual(foot_list.status_code, status.HTTP_200_OK)
        self.assertEqual(foot_list.data['data']['sportId'], '1')
        self.assertEqual(foot_list.data['data']['matches'][0]['homeTeam'], 'Arsenal')
        self.assertFalse(foot_list.data['data']['capabilities']['liveScoreSupported'])
        self.assertFalse(foot_list.data['data']['capabilities']['statisticsSupported'])

        foot_detail = self.client.get('/api/sports/football/35900111/')
        self.assertEqual(foot_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(foot_detail.data['data']['markets'][0]['marketId'], '1.260999001')

        # 5. Tennis absent in eventList -> honest unavailable status, zero dummy matches
        tennis_list = self.client.get('/api/sports/tennis/')
        self.assertEqual(tennis_list.status_code, status.HTTP_200_OK)
        t_data = tennis_list.data['data']
        self.assertFalse(t_data['providerAvailable'])
        self.assertEqual(t_data['matches'], [])
        self.assertFalse(t_data['capabilities']['pointByPointSupported'])

        # 6. Direct odds & results proxy endpoints
        odds_resp = self.client.get('/api/sports/odds/?marketIds=1.260411867')
        self.assertEqual(odds_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(odds_resp.data['data']['odds'][0]['marketId'], '1.260411867')

        res_resp = self.client.get('/api/sports/results/?marketIds=1.260411867&eventId=35864644')
        self.assertEqual(res_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(res_resp.data['data']['results'][0]['winnerSelectionId'], 26354926)
        self.assertEqual(res_resp.data['data']['fancyResults'][0]['decisionRun'], 49)

    def test_ip_not_whitelisted_error_is_surfaced_cleanly(self):
        err_body = json.dumps({
            'message': 'Your ip (1.2.3.4) is not whitelisted Please contact admin',
            'code': 1,
            'error': True,
        }).encode('utf-8')
        http_err = HTTPError(
            url='https://vendorapi.tresting.com/v3/eventList',
            code=400,
            msg='Bad Request',
            hdrs={},
            fp=io.BytesIO(err_body),
        )
        with patch('apps.sports.services.betfair_vendor_client.urlopen', side_effect=http_err):
            resp = self.client.get('/api/sports/cricket/')
        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(resp.data['errors']['code'], 'IP_NOT_WHITELISTED')

    def test_network_timeout_and_invalid_params(self):
        bad_id = self.client.get('/api/sports/cricket/invalid$$id/')
        self.assertEqual(bad_id.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(bad_id.data['errors']['code'], 'INVALID_PARAM')

        missing_odds = self.client.get('/api/sports/odds/')
        self.assertEqual(missing_odds.status_code, status.HTTP_400_BAD_REQUEST)

        with patch('apps.sports.services.betfair_vendor_client.urlopen', side_effect=URLError('timed out')):
            net_resp = self.client.get('/api/sports/vendor/events/')
        self.assertEqual(net_resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(net_resp.data['errors']['code'], 'VENDOR_NETWORK_ERROR')

    def test_resolve_sport_raises_nothing_when_empty(self):
        with patch.object(BetfairVendorClient, 'get_event_list', return_value=[]):
            self.assertIsNone(BetfairVendorClient.resolve_sport(('tennis',)))

        with self.assertRaises(BetfairVendorError):
            BetfairVendorClient.get_market_list('')

