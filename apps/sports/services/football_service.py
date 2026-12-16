"""
Football (Soccer) Service backed by Betfair Vendor Sports API.

Supports:
- Dynamic Soccer/Football sportId discovery via eventList
- Competitions & matches (`seriesList`, `matchList`)
- Markets & runners (`marketList`)
- Back/Lay match odds (`betfairOdds`)
- Match results (`betfairResults`)

Explicitly flags live match scores, match clock, first/second-half status, match events
(goals/cards/substitutions), and match statistics (possession/shots/corners) as unsupported
by BETFAIR API DOCUMENT.docx until a dedicated football live-score API is integrated.
"""
from typing import Any, Dict, List

from .betfair_vendor_client import BetfairVendorClient
from .cricket_service import derive_match_status
from .streaming_service import VideoStreamingService

FOOTBALL_CAPABILITIES = {
    'oddsSupported': True,
    'resultsSupported': True,
    'liveScoreSupported': False,
    'matchClockSupported': False,
    'halfStatusSupported': False,
    'eventsTimelineSupported': False,
    'statisticsSupported': False,
    'videoStreamSupported': False,
    'notice': (
        'Football/Soccer competitions, match markets, back/lay odds, and settled results come from the Betfair Vendor API. '
        'Live match score, match clock, 1st/2nd half status, goals/cards/substitutions, and possession/shots/corners '
        'are not included in BETFAIR API DOCUMENT.docx and require a dedicated football live-score provider endpoint.'
    ),
}


class FootballVendorService:
    """Dedicated domain service for Football (Soccer) competitions, matches, odds, and results."""

    SPORT_ALIASES = ('soccer', 'football')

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
                'sport': 'football',
                'sportId': None,
                'providerAvailable': False,
                'competitions': [],
                'matches': [],
                'capabilities': FOOTBALL_CAPABILITIES,
                'notice': 'Soccer/Football was not returned by vendor eventList.',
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
                    'sport': 'football',
                    'sportId': sport_entry['sportId'],
                    'status': st,
                }
            )

        matches.sort(
            key=lambda m: (
                0 if (' v ' in m.get('name', '').lower() or ' vs ' in m.get('name', '').lower()) else 1,
                0 if str(m.get('openDate') or '').startswith('2026') or str(m.get('openDate') or '').startswith('2027') else 1,
                0 if m['status'] == 'live' else 1,
                -(m.get('marketCount') or 0),
            )
        )

        return {
            'sport': 'football',
            'sportId': sport_entry['sportId'],
            'providerAvailable': True,
            'competitions': competitions,
            'matches': matches,
            'capabilities': FOOTBALL_CAPABILITIES,
        }

    @classmethod
    def get_match_detail(cls, event_id: str, refresh: bool = False) -> Dict[str, Any]:
        bundle = BetfairVendorClient.fetch_event_markets_and_results(event_id, refresh=refresh)
        primary = bundle['primary']
        return {
            'sport': 'football',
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
            'embedStreamUrl': VideoStreamingService.build_embed_url(event_id, sport='football'),
            'capabilities': {
                **FOOTBALL_CAPABILITIES,
                'videoStreamSupported': VideoStreamingService.is_streaming_enabled(),
            },
            'warnings': bundle['warnings'],
        }
