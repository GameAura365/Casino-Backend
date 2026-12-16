"""
Tennis Service backed by Betfair Vendor Sports API.

Important documentation boundary (BETFAIR API DOCUMENT.docx):
- The uploaded vendor document does NOT explicitly demonstrate Tennis examples or
  Tennis scoring/point-by-point/stats endpoints.
- At runtime, this service checks live `eventList` for a Tennis sport entry. If Tennis
  is exposed by the vendor account, it fetches tournaments, matches, markets, odds, and
  results; otherwise it returns a clear unavailable notice without inventing fake data.
- Set scores, game scores, point-by-point updates, server info, aces, double faults,
  and break points are explicitly marked unsupported until Tennis scoring docs are supplied.
"""
from typing import Any, Dict, List

from .betfair_vendor_client import BetfairVendorClient
from .cricket_service import derive_match_status
from .streaming_service import VideoStreamingService

TENNIS_CAPABILITIES = {
    'oddsSupported': False,
    'resultsSupported': False,
    'tennisProviderDocumented': False,
    'liveScoreSupported': False,
    'setGameScoresSupported': False,
    'pointByPointSupported': False,
    'serverInfoSupported': False,
    'statisticsSupported': False,
    'videoStreamSupported': False,
    'notice': (
        'BETFAIR API DOCUMENT.docx does not include Tennis-specific API examples or set/game/point-by-point/stats endpoints. '
        'Live Tennis markets will appear here if Tennis is returned by eventList after IP whitelisting; '
        'point-by-point, server, aces, double faults, and break points require additional vendor documentation.'
    ),
}


class TennisVendorService:
    """Dedicated domain service for Tennis tournaments, matches, odds, and availability."""

    SPORT_ALIASES = ('tennis',)

    @classmethod
    def get_matches(
        cls,
        *,
        competition_id: str = '',
        tournament: str = '',
        status_filter: str = 'all',
        refresh: bool = False,
    ) -> Dict[str, Any]:
        sport_entry = BetfairVendorClient.resolve_sport(cls.SPORT_ALIASES, refresh=refresh)
        if sport_entry is None:
            return {
                'sport': 'tennis',
                'sportId': None,
                'providerAvailable': False,
                'competitions': [],
                'matches': [],
                'capabilities': TENNIS_CAPABILITIES,
                'notice': (
                    'Tennis is not listed in the vendor eventList feed or has not been enabled on this account.'
                ),
            }

        competitions, raw_matches = BetfairVendorClient.fetch_matches_across_series(
            sport_entry['sportId'],
            competition_id=competition_id,
            tournament_filter=tournament,
            max_series=15,
            refresh=refresh,
        )

        norm_status = str(status_filter or 'all').strip().lower()
        matches: List[Dict[str, Any]] = []
        for m in raw_matches:
            st = derive_match_status(m.get('openDate'))
            if norm_status in ('live', 'upcoming', 'completed') and st != norm_status:
                continue
            matches.append(
                {
                    **m,
                    'sport': 'tennis',
                    'sportId': sport_entry['sportId'],
                    'status': st,
                }
            )

        matches.sort(
            key=lambda m: (
                0 if m['status'] == 'live' else 1,
                0 if (' v ' in m.get('name', '').lower() or ' vs ' in m.get('name', '').lower()) else 1,
                -(m.get('marketCount') or 0),
            )
        )

        caps = {
            **TENNIS_CAPABILITIES,
            'oddsSupported': True,
            'resultsSupported': True,
        }
        return {
            'sport': 'tennis',
            'sportId': sport_entry['sportId'],
            'providerAvailable': True,
            'competitions': competitions,
            'matches': matches,
            'capabilities': caps,
        }

    @classmethod
    def get_match_detail(cls, event_id: str, refresh: bool = False) -> Dict[str, Any]:
        bundle = BetfairVendorClient.fetch_event_markets_and_results(event_id, refresh=refresh)
        primary = bundle['primary']
        has_markets = bool(bundle['markets'])
        return {
            'sport': 'tennis',
            'eventId': str(event_id),
            'eventName': primary.get('eventName', ''),
            'competitionName': primary.get('competitionName', ''),
            'openDate': primary.get('openDate'),
            'status': (
                'completed'
                if bundle['has_results']
                else derive_match_status(primary.get('openDate'), inplay=bundle['is_inplay'])
            ),
            'markets': bundle['markets'],
            'results': bundle['results'],
            'embedStreamUrl': VideoStreamingService.build_embed_url(event_id, sport='tennis'),
            'capabilities': {
                **TENNIS_CAPABILITIES,
                'oddsSupported': has_markets,
                'resultsSupported': has_markets,
                'videoStreamSupported': VideoStreamingService.is_streaming_enabled(),
            },
            'warnings': bundle['warnings'],
        }
