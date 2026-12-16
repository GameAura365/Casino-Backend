"""
Cricket Service backed by Betfair Vendor Sports API.

Supports:
- Dynamic Cricket sportId discovery via eventList
- Tournaments / series (`seriesList`, domestic & international)
- Live & upcoming matches (`matchList`)
- Markets & runners (`marketList`)
- Match Odds (`betfairOdds`)
- Bookmaker & Fancy markets (`bookmakerFancy`)
- Match results & fancy settlement (`betfairResults`, `fancyResult`)

Explicitly marks live innings scorecard and ball-by-ball score feed as
unsupported by BETFAIR API DOCUMENT.docx unless a dedicated scoring feed is supplied.
"""
from datetime import datetime, timezone as dt_timezone
from typing import Any, Dict, List, Optional

from django.utils.dateparse import parse_datetime

from .betfair_vendor_client import BetfairVendorClient, BetfairVendorError
from .streaming_service import VideoStreamingService


def derive_match_status(open_date_str: Optional[str], inplay: bool = False) -> str:
    if inplay:
        return 'live'
    if not open_date_str:
        return 'upcoming'
    dt = parse_datetime(str(open_date_str))
    if dt is not None:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=dt_timezone.utc)
        now = datetime.now(dt_timezone.utc)
        if dt <= now:
            return 'live'
    return 'upcoming'


def classify_cricket_tier(region: str, tournament_name: str) -> str:
    reg = str(region or '').strip().upper()
    name = str(tournament_name or '').strip().lower()
    if reg in ('INT', 'INTL', 'GLOBAL') or any(
        kw in name for kw in ('world cup', 'icc', 'ashes', 'test series', 'odi', 't20i', 'international', 'tri-series')
    ):
        return 'international'
    return 'domestic'


CRICKET_CAPABILITIES = {
    'oddsSupported': True,
    'bookmakerFancySupported': True,
    'resultsSupported': True,
    'fancyResultsSupported': True,
    'liveScoreSupported': False,
    'ballByBallScoreSupported': False,
    'videoStreamSupported': False,
    'notice': (
        'Match odds, bookmaker, fancy markets, and settled results come from the Betfair Vendor API. '
        'Live innings scorecard and full ball-by-ball commentary are not included in BETFAIR API DOCUMENT.docx '
        '(fancy lines such as "1 to 25 Balls runs" are betting markets, not a ball-by-ball score feed).'
    ),
}


class CricketVendorService:
    """Dedicated domain service for Cricket tournaments, matches, odds, fancy, and results."""

    SPORT_ALIASES = ('cricket',)

    @classmethod
    def get_matches(
        cls,
        *,
        competition_id: str = '',
        tournament: str = '',
        status_filter: str = 'all',
        tier_filter: str = 'all',
        refresh: bool = False,
    ) -> Dict[str, Any]:
        sport_entry = BetfairVendorClient.resolve_sport(cls.SPORT_ALIASES, refresh=refresh)
        if sport_entry is None:
            return {
                'sport': 'cricket',
                'sportId': None,
                'providerAvailable': False,
                'competitions': [],
                'matches': [],
                'capabilities': CRICKET_CAPABILITIES,
                'notice': 'Cricket was not returned by vendor eventList.',
            }

        competitions, raw_matches = BetfairVendorClient.fetch_matches_across_series(
            sport_entry['sportId'],
            competition_id=competition_id,
            tournament_filter=tournament,
            refresh=refresh,
        )

        norm_status = str(status_filter or 'all').strip().lower()
        norm_tier = str(tier_filter or 'all').strip().lower()

        enriched: List[Dict[str, Any]] = []
        for m in raw_matches:
            st = derive_match_status(m.get('openDate'))
            tier = classify_cricket_tier(m.get('competitionRegion', ''), m.get('competitionName', ''))
            if norm_status in ('live', 'upcoming', 'completed') and st != norm_status:
                continue
            if norm_tier in ('international', 'domestic') and tier != norm_tier:
                continue
            enriched.append(
                {
                    **m,
                    'sport': 'cricket',
                    'sportId': sport_entry['sportId'],
                    'status': st,
                    'tier': tier,
                }
            )

        enriched.sort(
            key=lambda m: (
                0 if m['status'] == 'live' else 1,
                0 if (' v ' in m.get('name', '').lower() or ' vs ' in m.get('name', '').lower()) else 1,
                -(m.get('marketCount') or 0),
            )
        )

        return {
            'sport': 'cricket',
            'sportId': sport_entry['sportId'],
            'providerAvailable': True,
            'competitions': [
                {**c, 'tier': classify_cricket_tier(c.get('region', ''), c.get('name', ''))}
                for c in competitions
            ],
            'matches': enriched,
            'capabilities': CRICKET_CAPABILITIES,
        }

    @classmethod
    def get_match_detail(cls, event_id: str, refresh: bool = False) -> Dict[str, Any]:
        bundle = BetfairVendorClient.fetch_event_markets_and_results(event_id, refresh=refresh)
        warnings = list(bundle['warnings'])

        bookmaker_fancy: Dict[str, List[Dict[str, Any]]] = {'bookmaker': [], 'fancy': []}
        fancy_results: List[Dict[str, Any]] = []

        try:
            bookmaker_fancy = BetfairVendorClient.get_bookmaker_fancy(event_id, refresh=refresh)
        except BetfairVendorError as exc:
            warnings.append(f'bookmakerFancy unavailable: {exc.message}')

        try:
            fancy_results = BetfairVendorClient.get_fancy_result(event_id, refresh=refresh)
        except BetfairVendorError as exc:
            warnings.append(f'fancyResult unavailable: {exc.message}')

        primary = bundle['primary']
        return {
            'sport': 'cricket',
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
            'bookmaker': bookmaker_fancy.get('bookmaker', []),
            'fancy': bookmaker_fancy.get('fancy', []),
            'results': bundle['results'],
            'fancyResults': fancy_results,
            'embedStreamUrl': VideoStreamingService.build_embed_url(event_id, sport='cricket'),
            'capabilities': {
                **CRICKET_CAPABILITIES,
                'videoStreamSupported': VideoStreamingService.is_streaming_enabled(),
            },
            'warnings': warnings,
        }
