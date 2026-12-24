"""Regression tests for sports API latency improvements (keep-alive, fan-out, composite cache)."""
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.sports.services.betfair_vendor_client import (
    BetfairVendorClient,
    BetfairVendorError,
    _VendorConnectionPool,
)
from apps.sports.views import _cached_sports_payload


class _FakeKeepAliveConnection:
    def __init__(self):
        self.sock = object()
        self.requests = []
        self.closed = False

    def connect(self):
        return None

    def request(self, method, path, headers=None):
        self.requests.append((method, path, headers))

    def getresponse(self):
        resp = MagicMock()
        resp.status = 200
        resp.read.return_value = b'{"ok": true}'
        resp.will_close = False
        return resp

    def close(self):
        self.closed = True
        self.sock = None


@override_settings(
    CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'perf-test'}}
)
class SportsPerformanceTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_vendor_pool_reuses_tls_connection(self):
        conn = _FakeKeepAliveConnection()
        pool = _VendorConnectionPool()
        with patch.object(pool, '_new_connection', return_value=conn) as new_conn:
            url = 'https://vendorapi.tresting.com/v3/eventList'
            for _ in range(3):
                status, body = pool.request(url, headers={'Accept': 'application/json'}, timeout=5, force_ipv4=True)
                self.assertEqual(status, 200)
                self.assertEqual(body, b'{"ok": true}')
        self.assertEqual(new_conn.call_count, 1)
        self.assertEqual(len(conn.requests), 3)
        self.assertFalse(conn.closed)

    @override_settings(BETFAIR_FANCY_RESULT_URL='')
    def test_fetch_event_bundle_loads_all_feeds(self):
        def _mock_request(endpoint, params=None, cache_ttl=None, refresh=False, **kwargs):
            if endpoint == 'marketList':
                return [
                    {
                        'marketId': '1.100',
                        'eventId': '36463580',
                        'eventName': 'Team A v Team B',
                        'marketName': 'Match Odds',
                        'runners': [{'selectionId': 11, 'runnerName': 'Team A'}],
                    }
                ]
            if endpoint == 'betfairOdds':
                return [
                    {
                        'marketId': '1.100',
                        'status': 'OPEN',
                        'inplay': True,
                        'runners': [
                            {
                                'selectionId': 11,
                                'status': 'ACTIVE',
                                'ex': {
                                    'availableToBack': [{'price': 2.5, 'size': 100}],
                                    'availableToLay': [{'price': 2.6, 'size': 100}],
                                },
                            }
                        ],
                    }
                ]
            if endpoint == 'betfairResults':
                return [{'marketId': '1.100', 'winnerSelectionId': '11', 'status': True}]
            if endpoint == 'bookmakerFancy':
                return [{'gtype': 'bookmaker', 'mname': 'Bookmaker'}, {'gtype': 'fancy', 'mname': 'Fancy'}]
            if endpoint == 'fancyResult':
                return [{'fancyName': 'Total Runs'}]
            return []

        with patch.object(BetfairVendorClient, '_request_json', side_effect=_mock_request) as mocked:
            bundle = BetfairVendorClient.fetch_event_bundle(
                '36463580', include_fancy=True, refresh=True
            )
        self.assertEqual(bundle['markets'][0]['marketStatus'], 'OPEN')
        self.assertEqual(bundle['markets'][0]['runners'][0]['availableToBack'][0]['price'], 2.5)
        self.assertTrue(bundle['is_inplay'])
        self.assertEqual(bundle['bookmaker'][0]['name'], 'Bookmaker')
        self.assertEqual(bundle['fancy'][0]['name'], 'Fancy')
        self.assertEqual(bundle['fancyResults'][0]['fancyName'], 'Total Runs')
        called = {call.args[0] for call in mocked.call_args_list}
        self.assertEqual(
            called,
            {'marketList', 'betfairOdds', 'betfairResults', 'bookmakerFancy', 'fancyResult'},
        )

    def test_composite_cache_skips_duplicate_fanout_until_refresh(self):
        calls = {'n': 0}

        def producer():
            calls['n'] += 1
            return {'matches': [{'eventId': '1'}]}

        first = _cached_sports_payload('test:key', False, producer)
        second = _cached_sports_payload('test:key', False, producer)
        self.assertEqual(first, second)
        self.assertEqual(calls['n'], 1)

        _cached_sports_payload('test:key', True, producer)
        self.assertEqual(calls['n'], 2)

    def test_vendor_http_error_mapping(self):
        with self.assertRaises(BetfairVendorError) as ctx:
            BetfairVendorClient._raise_for_vendor_status(429, '', 'betfairOdds')
        self.assertEqual(ctx.exception.code, 'RATE_LIMITED')
        with self.assertRaises(BetfairVendorError) as ctx:
            BetfairVendorClient._raise_for_vendor_status(400, '', 'marketList')
        self.assertEqual(ctx.exception.status_code, 502)
