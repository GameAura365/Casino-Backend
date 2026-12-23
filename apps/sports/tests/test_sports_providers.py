"""Tests verifying Betfair Vendor sports feeds and clean disabled fallback without fake data."""
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, reverse
from rest_framework.test import APIClient

from apps.sports.services import BetfairSportsService


class SportsProvidersTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()

    @override_settings(BETFAIR_VENDOR_ENABLED=False)
    def test_all_sports_return_clean_unavailable_without_fake_data(self):
        self.assertFalse(BetfairSportsService.is_configured())

        for sport_key in ('cricket', 'football', 'tennis', 'horse-racing', 'greyhound'):
            feed = BetfairSportsService.get_matches(sport_key)
            self.assertEqual(feed['sport'], sport_key)
            self.assertFalse(feed['providerAvailable'])
            self.assertEqual(feed['matches'], [])

            res = self.client.get(f'/api/sports/{sport_key}/')
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()['data']['matches'], [])
            self.assertFalse(res.json()['data']['providerAvailable'])

    def test_removed_old_cricket_database_endpoints(self):
        for route_name in (
            'sports:cricket-usage',
            'sports:cricket-search',
            'sports:cricket-player-stats',
        ):
            with self.assertRaises(NoReverseMatch):
                reverse(route_name)

        res = self.client.get('/api/sports/cricket/players/virat-kohli/')
        self.assertEqual(res.status_code, 404)
