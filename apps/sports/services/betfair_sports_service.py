"""
Unified Betfair Vendor Services for Cricket, Football, Tennis, Horse Racing & Greyhound.

Parameterized via SPORT_SPECS so there is zero duplicated code across sports:
- Cricket (`4`): matches, Match Odds, Bookmaker & Fancy, Match/Fancy Results
- Football (`1`, alias Soccer): matches, Match Odds, Results
- Tennis (`2`): matches, Match Odds, Results
- Horse Racing (`7`): racingSeriesList, racingMatchList, racingMarketList, betfairRacingOdds, Results
- Greyhound (`4339`): racingSeriesList, racingMatchList, racingMarketList, betfairRacingOdds, Results
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings
from django.core.cache import cache

from apps.sports.models import SportsMatchVisibility
from .betfair_vendor_client import BetfairVendorClient, BetfairVendorError, split_match_teams
from .streaming_service import VideoStreamingService

MAX_INLINE_ODDS_EVENTS = 20
MAX_INLINE_RACING_EVENTS = 8
_DRAW_NAMES = frozenset({'the draw', 'draw', 'x'})
VISIBILITY_VERSION_CACHE_KEY = 'sports:visibility_version'


def get_visibility_version() -> int:
    try:
        return int(cache.get(VISIBILITY_VERSION_CACHE_KEY) or 1)
    except (TypeError, ValueError):
        return 1


def bump_visibility_version() -> int:
    next_ver = get_visibility_version() + 1
    cache.set(VISIBILITY_VERSION_CACHE_KEY, next_ver, timeout=None)
    return next_ver


def get_disabled_event_ids(sport_key: Optional[str] = None) -> set[str]:
    qs = SportsMatchVisibility.objects.filter(is_enabled=False)
    if sport_key:
        qs = qs.filter(sport=sport_key)
    return {str(eid).strip() for eid in qs.values_list('external_event_id', flat=True) if str(eid).strip()}


def is_event_enabled(event_id: str) -> bool:
    clean_id = str(event_id or '').strip()
    if not clean_id:
        return False
    return not SportsMatchVisibility.objects.filter(
        external_event_id=clean_id,
        is_enabled=False,
    ).exists()


def set_match_visibility(
    event_id: str,
    *,
    sport_key: str,
    is_enabled: bool,
    match_name: str = '',
    actor=None,
) -> Dict[str, Any]:
    clean_id = str(event_id or '').strip()[:128]
    obj, _ = SportsMatchVisibility.objects.update_or_create(
        external_event_id=clean_id,
        defaults={
            'sport': sport_key,
            'match_name': str(match_name or '').strip()[:255],
            'is_enabled': bool(is_enabled),
            'updated_by': actor if getattr(actor, 'is_authenticated', False) else None,
        },
    )
    bump_visibility_version()
    return {
        'eventId': obj.external_event_id,
        'sport': obj.sport,
        'matchName': obj.match_name,
        'isEnabled': bool(obj.is_enabled),
        'updatedAt': obj.updated_at.isoformat() if obj.updated_at else None,
    }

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


def _derive_match_status(
    open_date: Any,
    *,
    is_inplay: bool = False,
    has_results: bool = False,
    market_status: str = '',
) -> str:
    if has_results or str(market_status or '').strip().upper() == 'CLOSED':
        return 'completed'
    dt = _parse_open_date(open_date)
    if dt is None:
        return 'live' if is_inplay else 'upcoming'
    now = datetime.now(dt_timezone.utc)
    # Never let stale events / season outrights (>12h past start) stay marked live.
    if (now - dt) > timedelta(hours=12):
        return 'completed'
    if is_inplay:
        return 'live'
    if dt > now:
        return 'upcoming'
    return 'live'


def _match_sort_key(item: Dict[str, Any]) -> Tuple[int, float, str]:
    """Order All matches cleanly: today live (asc) -> upcoming (asc) -> completed (most recent first)."""
    status_val = item.get('status') or 'upcoming'
    rank = {'live': 0, 'upcoming': 1, 'completed': 2}.get(status_val, 9)
    dt = _parse_open_date(item.get('openDate'))
    if rank == 2:
        ts = -(dt.timestamp()) if dt is not None else 0.0
    else:
        ts = dt.timestamp() if dt is not None else float('inf')
    return (rank, ts, str(item.get('eventId') or ''))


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
        include_disabled: bool = False,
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

        disabled_ids = get_disabled_event_ids(sport_key)

        normalized_matches: List[Dict[str, Any]] = []
        for m in raw_matches:
            ev_id = str(m.get('eventId') or '').strip()
            is_enabled = ev_id not in disabled_ids
            if not include_disabled and not is_enabled:
                continue

            comp_name = m.get('competitionName') or ''
            if tf and tf not in comp_name.lower() and tf not in m.get('name', '').lower():
                continue

            status_val = _derive_match_status(m.get('openDate'))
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
                    'isEnabled': is_enabled,
                }
            )

        normalized_matches.sort(key=_match_sort_key)

        cls._hydrate_match_rows(
            normalized_matches,
            is_racing=is_racing,
            has_bookmaker_fancy=bool(spec['has_bookmaker_fancy']),
            refresh=refresh,
        )

        if st_filter != 'all':
            normalized_matches = [m for m in normalized_matches if m.get('status') == st_filter]

        normalized_matches.sort(key=_match_sort_key)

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

    @staticmethod
    def _pick_primary_market(markets: List[Dict[str, Any]], *, is_racing: bool) -> Optional[Dict[str, Any]]:
        if not markets:
            return None
        if is_racing:
            return markets[0]
        for m in markets:
            if str(m.get('marketName') or '').strip().lower() == 'match odds':
                return m
        for m in markets:
            if 'match odds' in str(m.get('marketName') or '').strip().lower():
                return m
        return markets[0]

    @staticmethod
    def _build_inline_slot(runner: Dict[str, Any], odds_runner: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        back_list = (odds_runner or {}).get('availableToBack') or []
        lay_list = (odds_runner or {}).get('availableToLay') or []
        return {
            'selectionId': runner.get('selectionId'),
            'runnerName': str(runner.get('runnerName') or '').strip(),
            'status': (odds_runner or {}).get('status') or 'ACTIVE',
            'back': back_list[0] if back_list else None,
            'lay': lay_list[0] if lay_list else None,
        }

    @classmethod
    def _extract_inline_odds(
        cls,
        match: Dict[str, Any],
        market: Dict[str, Any],
        odds: Optional[Dict[str, Any]],
        *,
        has_bookmaker_fancy: bool,
    ) -> Optional[Dict[str, Any]]:
        runners = list(market.get('runners') or [])
        if not runners:
            return None

        odds_runners = {
            str(r.get('selectionId')): r
            for r in (odds or {}).get('runners', [])
            if r.get('selectionId') is not None
        }

        slot_1: Optional[Dict[str, Any]] = None
        slot_x: Optional[Dict[str, Any]] = None
        slot_2: Optional[Dict[str, Any]] = None
        non_draw: List[Dict[str, Any]] = []

        home_low = str(match.get('homeTeam') or '').strip().lower()
        away_low = str(match.get('awayTeam') or '').strip().lower()

        for r in runners:
            rname = str(r.get('runnerName') or '').strip()
            rname_low = rname.lower()
            slot = cls._build_inline_slot(r, odds_runners.get(str(r.get('selectionId'))))
            if rname_low in _DRAW_NAMES or str(r.get('selectionId')) == '58805':
                slot_x = slot
            else:
                non_draw.append(slot)

        if len(non_draw) >= 1 and away_low and non_draw[0]['runnerName'].lower() == away_low and len(non_draw) >= 2:
            slot_1, slot_2 = non_draw[1], non_draw[0]
        else:
            if home_low:
                for candidate in non_draw:
                    if candidate['runnerName'].lower() == home_low:
                        slot_1 = candidate
                        break
            if away_low:
                for candidate in non_draw:
                    if candidate is not slot_1 and candidate['runnerName'].lower() == away_low:
                        slot_2 = candidate
                        break
            remaining = [c for c in non_draw if c is not slot_1 and c is not slot_2]
            if slot_1 is None and remaining:
                slot_1 = remaining.pop(0)
            if slot_2 is None and remaining:
                slot_2 = remaining.pop(0)

        market_count = int(match.get('marketCount') or 0)
        return {
            'marketId': market['marketId'],
            'marketName': market.get('marketName') or 'Match Odds',
            'marketStatus': (odds or {}).get('status') or 'OPEN',
            'inplay': bool((odds or {}).get('inplay', False)),
            'hasFancy': bool(has_bookmaker_fancy and market_count > 1),
            'hasBookmaker': bool(has_bookmaker_fancy and market_count >= 1),
            'slots': {
                '1': slot_1,
                'X': slot_x,
                '2': slot_2,
            },
        }

    @classmethod
    def _hydrate_match_rows(
        cls,
        matches: List[Dict[str, Any]],
        *,
        is_racing: bool,
        has_bookmaker_fancy: bool,
        refresh: bool = False,
    ) -> None:
        """
        Safely attach primary market 1/X/2 inline odds and check betfairResults/CLOSED status
        on top visible match rows so settled matches immediately move to 'completed'.
        """
        for m in matches:
            m.setdefault('inlineOdds', None)

        limit = MAX_INLINE_RACING_EVENTS if is_racing else MAX_INLINE_ODDS_EVENTS
        targets = [m for m in matches[:limit] if m.get('eventId')]
        if not targets:
            return

        market_fn = BetfairVendorClient.get_racing_market_list if is_racing else BetfairVendorClient.get_market_list
        primary_by_event: Dict[str, Dict[str, Any]] = {}

        def _fetch_primary(ev_id: str) -> Tuple[str, Optional[Dict[str, Any]]]:
            markets = market_fn(ev_id, refresh=refresh)
            return ev_id, cls._pick_primary_market(markets, is_racing=is_racing)

        with ThreadPoolExecutor(max_workers=min(8, len(targets))) as pool:
            futures = [pool.submit(_fetch_primary, str(m['eventId'])) for m in targets]
            for fut in as_completed(futures):
                try:
                    ev_id, primary = fut.result()
                    if primary and primary.get('marketId'):
                        primary_by_event[ev_id] = primary
                except (BetfairVendorError, Exception):
                    continue

        if not primary_by_event:
            return

        market_ids = list({p['marketId'] for p in primary_by_event.values() if p.get('marketId')})
        odds_by_market: Dict[str, Dict[str, Any]] = {}
        results_by_market: Dict[str, Dict[str, Any]] = {}

        def _safe_load_odds():
            nonlocal odds_by_market
            try:
                odds_by_market = BetfairVendorClient._load_odds(market_ids, is_racing=is_racing, refresh=refresh)
            except (BetfairVendorError, Exception):
                odds_by_market = {}

        def _safe_load_results():
            nonlocal results_by_market
            try:
                for res_item in BetfairVendorClient.get_betfair_results(market_ids, refresh=refresh):
                    mid = str(res_item.get('marketId') or '').strip()
                    if mid:
                        results_by_market[mid] = res_item
            except (BetfairVendorError, Exception):
                results_by_market = {}

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_odds = pool.submit(_safe_load_odds)
            f_res = pool.submit(_safe_load_results)
            f_odds.result()
            f_res.result()

        for m in targets:
            ev_id = str(m['eventId'])
            primary = primary_by_event.get(ev_id)
            if not primary:
                continue
            mid = primary['marketId']
            odds = odds_by_market.get(mid)
            res = results_by_market.get(mid)
            has_declared_result = bool(res and (res.get('winnerSelectionId') or res.get('isRefund')))
            market_status = str((odds or {}).get('status') or '')

            m['inlineOdds'] = cls._extract_inline_odds(
                m,
                primary,
                odds,
                has_bookmaker_fancy=has_bookmaker_fancy,
            )
            m['status'] = _derive_match_status(
                m.get('openDate'),
                is_inplay=bool((odds or {}).get('inplay', False)),
                has_results=has_declared_result,
                market_status=market_status,
            )
            if has_declared_result and res:
                if res.get('isRefund'):
                    m['result'] = 'Match Void / Refunded'
                elif res.get('winnerSelectionId'):
                    win_id = str(res['winnerSelectionId'])
                    winner_name = next(
                        (
                            str(r.get('runnerName') or '').strip()
                            for r in primary.get('runners') or []
                            if str(r.get('selectionId')) == win_id
                        ),
                        '',
                    )
                    m['winnerSelectionId'] = win_id
                    if winner_name:
                        m['result'] = f'Winner: {winner_name}'

    @classmethod
    def get_match_detail(
        cls,
        sport_key: str,
        event_id: str,
        *,
        refresh: bool = False,
        include_disabled: bool = False,
    ) -> Dict[str, Any]:
        if not include_disabled and not is_event_enabled(event_id):
            raise BetfairVendorError(
                'This match is currently disabled by admin.',
                code='MATCH_DISABLED',
                status_code=403,
            )
        spec = SPORT_SPECS[sport_key]
        is_racing = bool(spec['is_racing'])
        # Fetch all event feeds in parallel waves; bookmaker/fancy are optional.
        market_bundle = BetfairVendorClient.fetch_event_bundle(
            event_id,
            is_racing=is_racing,
            include_fancy=bool(spec['has_bookmaker_fancy']),
            refresh=refresh,
        )
        primary = market_bundle['primary']
        warnings: List[str] = list(market_bundle['warnings'])
        bookmaker: List[Dict[str, Any]] = market_bundle['bookmaker']
        fancy: List[Dict[str, Any]] = market_bundle['fancy']
        fancy_results: List[Dict[str, Any]] = market_bundle['fancyResults']

        open_date = primary.get('openDate') or primary.get('marketStartTime')
        primary_market_status = ''
        if market_bundle.get('markets'):
            primary_market_status = str(market_bundle['markets'][0].get('marketStatus') or '')
        status_val = _derive_match_status(
            open_date,
            is_inplay=market_bundle['is_inplay'],
            has_results=market_bundle['has_results'],
            market_status=primary_market_status,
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

