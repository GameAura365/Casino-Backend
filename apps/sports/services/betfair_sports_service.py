"""
Unified Betfair Vendor Services for Cricket, Football, Tennis, Horse Racing & Greyhound.

Parameterized via SPORT_SPECS so there is zero duplicated code across sports:
- Cricket (`4`): matches, Match Odds, Bookmaker & Fancy, Match/Fancy Results
- Football (`1`, alias Soccer): matches, Match Odds, Results
- Tennis (`2`): matches, Match Odds, Results
- Horse Racing (`7`): racingSeriesList, racingMatchList, racingMarketList, betfairRacingOdds, Results
- Greyhound (`4339`): racingSeriesList, racingMatchList, racingMarketList, betfairRacingOdds, Results
"""
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings

from .betfair_vendor_client import BetfairVendorClient, BetfairVendorError, split_match_teams
from .streaming_service import VideoStreamingService

SPORT_SPECS: Dict[str, Dict[str, Any]] = {
    'cricket': {
        'aliases': ('cricket',),
        'default_id': '4',
        'is_racing': False,
        'has_bookmaker_fancy': True,
        'capabilities': {
            'oddsSupported': True,
            'bookmakerFancySupported': True,
            'resultsSupported': True,
            'fancyResultsSupported': True,
            'liveScoreSupported': False,
            'ballByBallScoreSupported': False,
            'statisticsSupported': False,
            'notice': 'Powered by Betfair Vendor API (Match Odds, Bookmaker, Fancy, and Results).',
        },
    },
    'football': {
        'aliases': ('soccer', 'football'),
        'default_id': '1',
        'is_racing': False,
        'has_bookmaker_fancy': False,
        'capabilities': {
            'oddsSupported': True,
            'bookmakerFancySupported': False,
            'resultsSupported': True,
            'fancyResultsSupported': False,
            'liveScoreSupported': False,
            'matchClockSupported': False,
            'halvesStatusSupported': False,
            'matchEventsSupported': False,
            'statisticsSupported': False,
            'notice': 'Powered by Betfair Vendor API (Football / Soccer Match Odds and Results).',
        },
    },
    'tennis': {
        'aliases': ('tennis',),
        'default_id': '2',
        'is_racing': False,
        'has_bookmaker_fancy': False,
        'capabilities': {
            'oddsSupported': True,
            'bookmakerFancySupported': False,
            'resultsSupported': True,
            'fancyResultsSupported': False,
            'liveScoreSupported': False,
            'setGameScoresSupported': False,
            'pointByPointSupported': False,
            'serverInfoSupported': False,
            'statisticsSupported': False,
            'notice': 'Powered by Betfair Vendor API (Tennis Match Odds and Results).',
        },
    },
    'horse-racing': {
        'aliases': ('horse racing', 'horse-racing', 'horseracing'),
        'default_id': '7',
        'is_racing': True,
        'has_bookmaker_fancy': False,
        'capabilities': {
            'oddsSupported': True,
            'bookmakerFancySupported': False,
            'resultsSupported': True,
            'fancyResultsSupported': False,
            'liveScoreSupported': False,
            'statisticsSupported': True,
            'notice': 'Powered by Betfair Vendor Racing API (Horse Racing sportId=7).',
        },
    },
    'greyhound': {
        'aliases': ('greyhound', 'greyhound racing', 'greyhounds'),
        'default_id': '4339',
        'is_racing': True,
        'has_bookmaker_fancy': False,
        'capabilities': {
            'oddsSupported': True,
            'bookmakerFancySupported': False,
            'resultsSupported': True,
            'fancyResultsSupported': False,
            'liveScoreSupported': False,
            'statisticsSupported': True,
            'notice': 'Powered by Betfair Vendor Racing API (Greyhound Racing sportId=4339).',
        },
    },
}


def _parse_open_date(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    text = str(raw).strip()
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=dt_timezone.utc)
    return dt


def _derive_match_status(open_date: Any, *, is_inplay: bool = False, has_results: bool = False) -> str:
    if has_results:
        return 'completed'
    if is_inplay:
        return 'live'
    dt = _parse_open_date(open_date)
    if dt is None:
        return 'upcoming'
    now = datetime.now(dt_timezone.utc)
    if dt > now:
        return 'upcoming'
    if (now - dt) <= timedelta(hours=12):
        return 'live'
    return 'completed'


def _classify_cricket_tier(competition_name: str, region: str) -> str:
    name_low = (competition_name or '').lower()
    reg_up = (region or '').upper()
    intl_tokens = ('icc', 'world cup', 'test', 'odi', 't20i', 'asia cup', 'ashes', 'champions')
    if reg_up in ('INTL', 'GLOBAL', 'WORLD') or any(tok in name_low for tok in intl_tokens):
        return 'international'
    return 'domestic'


class BetfairSportsService:
    """Unified service for Cricket, Football, Tennis, Horse Racing, and Greyhound via Betfair Vendor."""

    @staticmethod
    def is_configured() -> bool:
        return bool(getattr(settings, 'BETFAIR_VENDOR_ENABLED', True))

    @classmethod
    def _resolve_sport_id(cls, sport_key: str, *, refresh: bool = False) -> Tuple[Optional[str], bool]:
        spec = SPORT_SPECS[sport_key]
        if spec['is_racing']:
            # Racing sports use explicit documented sportId 7 (Horse Racing) and 4339 (Greyhound).
            resolved = BetfairVendorClient.resolve_sport(spec['aliases'], refresh=refresh)
            return (resolved['sportId'] if resolved else spec['default_id']), True

        resolved = BetfairVendorClient.resolve_sport(spec['aliases'], refresh=refresh)
        if resolved:
            return resolved['sportId'], True
        return spec['default_id'], False

    @classmethod
    def get_matches(
        cls,
        sport_key: str,
        *,
        competition_id: str = '',
        tournament: str = '',
        status_filter: str = 'all',
        tier_filter: str = 'all',
        refresh: bool = False,
    ) -> Dict[str, Any]:
        spec = SPORT_SPECS[sport_key]
        is_racing = bool(spec['is_racing'])

        if not cls.is_configured():
            return {
                'sport': sport_key,
                'sportId': None,
                'providerName': 'Unconfigured',
                'providerAvailable': False,
                'competitions': [],
                'matches': [],
                'capabilities': {
                    **spec['capabilities'],
                    'oddsSupported': False,
                    'resultsSupported': False,
                    'videoStreamSupported': VideoStreamingService.is_streaming_enabled(),
                },
                'notice': f'{sport_key.title()} Betfair Vendor integration is disabled (BETFAIR_VENDOR_ENABLED=false).',
            }

        sport_id, matched_live = cls._resolve_sport_id(sport_key, refresh=refresh)
        series, raw_matches = BetfairVendorClient.fetch_matches_for_sport(
            sport_id,
            competition_id=competition_id,
            tournament_filter=tournament,
            is_racing=is_racing,
            refresh=refresh,
        )

        tf = (tournament or '').strip().lower()
        st_filter = (status_filter or 'all').strip().lower()
        tr_filter = (tier_filter or 'all').strip().lower()

        competitions = [
            {
                **c,
                'tier': _classify_cricket_tier(c.get('name', ''), c.get('region', ''))
                if sport_key == 'cricket'
                else 'all',
            }
            for c in series
        ]

        normalized_matches: List[Dict[str, Any]] = []
        for m in raw_matches:
            comp_name = m.get('competitionName') or ''
            if tf and tf not in comp_name.lower() and tf not in m.get('name', '').lower():
                continue

            status_val = _derive_match_status(m.get('openDate'))
            if st_filter != 'all' and status_val != st_filter:
                continue

            tier = _classify_cricket_tier(comp_name, m.get('competitionRegion', '')) if sport_key == 'cricket' else 'all'
            if sport_key == 'cricket' and tr_filter in ('international', 'domestic') and tier != tr_filter:
                continue

            normalized_matches.append(
                {
                    **m,
                    'sport': sport_key,
                    'sportId': sport_id,
                    'tier': tier,
                    'status': status_val,
                }
            )

        status_rank = {'live': 0, 'upcoming': 1, 'completed': 2}
        normalized_matches.sort(key=lambda item: (status_rank.get(item.get('status'), 9), item.get('openDate') or '9999'))

        return {
            'sport': sport_key,
            'sportId': sport_id,
            'providerName': 'Betfair Vendor API',
            'providerAvailable': True,
            'competitions': competitions,
            'matches': normalized_matches,
            'capabilities': {
                **spec['capabilities'],
                'videoStreamSupported': VideoStreamingService.is_streaming_enabled(),
            },
            'notice': None if matched_live else f'Using default sportId={sport_id} (eventList fallback).',
        }

    @classmethod
    def get_match_detail(
        cls,
        sport_key: str,
        event_id: str,
        *,
        refresh: bool = False,
    ) -> Dict[str, Any]:
        spec = SPORT_SPECS[sport_key]
        is_racing = bool(spec['is_racing'])
        market_bundle = BetfairVendorClient.fetch_event_markets_and_results(
            event_id,
            is_racing=is_racing,
            refresh=refresh,
        )
        primary = market_bundle['primary']
        warnings: List[str] = list(market_bundle['warnings'])

        bookmaker: List[Dict[str, Any]] = []
        fancy: List[Dict[str, Any]] = []
        fancy_results: List[Dict[str, Any]] = []

        if spec['has_bookmaker_fancy']:
            try:
                bf = BetfairVendorClient.get_bookmaker_fancy(event_id, refresh=refresh)
                bookmaker = bf.get('bookmaker', [])
                fancy = bf.get('fancy', [])
            except BetfairVendorError:
                # Some upcoming/outright markets do not publish bookmaker/fancy feeds yet.
                bookmaker = []
                fancy = []

            try:
                fancy_results = BetfairVendorClient.get_fancy_result(event_id, refresh=refresh)
            except BetfairVendorError:
                # Vendor returns HTTP 400 when no fancy outcomes have been declared yet.
                fancy_results = []

        open_date = primary.get('openDate') or primary.get('marketStartTime')
        status_val = _derive_match_status(
            open_date,
            is_inplay=market_bundle['is_inplay'],
            has_results=market_bundle['has_results'],
        )
        event_name = primary.get('eventName') or ''
        runners_for_name = primary.get('runners') or []
        home_team, away_team = split_match_teams(event_name, runners_for_name)

        return {
            'sport': sport_key,
            'providerName': 'Betfair Vendor API',
            'eventId': str(event_id),
            'eventName': event_name or f'{home_team} vs {away_team}',
            'competitionId': primary.get('competitionId', ''),
            'competitionName': primary.get('competitionName', ''),
            'venue': {'name': primary['venue']} if primary.get('venue') else None,
            'countryCode': primary.get('countryCode', ''),
            'timezone': primary.get('timezone', 'GMT'),
            'openDate': open_date,
            'status': status_val,
            'markets': market_bundle['markets'],
            'bookmaker': bookmaker,
            'fancy': fancy,
            'results': market_bundle['results'],
            'fancyResults': fancy_results,
            'capabilities': {
                **spec['capabilities'],
                'videoStreamSupported': VideoStreamingService.is_streaming_enabled(),
            },
            'warnings': warnings,
        }

