"""
Reusable Betfair Vendor Sports API Client (https://vendorapi.tresting.com/v3/).

Implements the 8 documented endpoints:
1. eventList       - retrieve available sports
2. seriesList      - retrieve tournaments / competitions for a sportId
3. matchList       - retrieve matches for a sportId + competitionId
4. marketList      - retrieve match markets and runners for an eventId
5. betfairOdds     - retrieve available back & lay odds for marketIds
6. bookmakerFancy  - retrieve bookmaker and fancy markets for an eventId
7. betfairResults  - retrieve match/market settlement results for marketIds
8. fancyResult     - retrieve fancy market results for an eventId

Zero sample IDs are hardcoded for production requests. Credentials/tokens (if supplied
by the provider) come exclusively from environment variables and are never logged.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger('apps.sports')

SAFE_ID_RE = re.compile(r'^[A-Za-z0-9._:-]{1,64}$')


class BetfairVendorError(Exception):
    """Structured upstream error raised by BetfairVendorClient."""

    def __init__(
        self,
        message: str,
        code: str = 'VENDOR_API_ERROR',
        status_code: int = 502,
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


def validate_vendor_id(raw_value: Any, field_name: str = 'id') -> str:
    clean = str(raw_value or '').strip()
    if not clean or not SAFE_ID_RE.match(clean):
        raise BetfairVendorError(
            f'Invalid {field_name} format.',
            code='INVALID_PARAM',
            status_code=400,
        )
    return clean


def split_match_teams(match_name: str, runners: Optional[List[Dict[str, Any]]] = None) -> Tuple[str, str]:
    """Extract clean Home vs Away labels from vendor match name or runners."""
    if runners and len(runners) >= 2:
        r0 = str(runners[0].get('runnerName') or runners[0].get('name') or '').strip()
        r1 = str(runners[1].get('runnerName') or runners[1].get('name') or '').strip()
        if r0 and r1:
            return r0[:150], r1[:150]

    raw = str(match_name or '').strip()
    for sep in (' vs ', ' v ', ' VS ', ' V '):
        if sep in raw:
            parts = raw.split(sep, 1)
            return (parts[0].strip() or 'Home')[:150], (parts[1].strip() or 'Away')[:150]
    return (raw or 'Team A')[:150], 'Team B'


def normalize_market_item(item: Dict[str, Any]) -> Dict[str, Any]:
    event_obj = item.get('event') or {}
    comp_obj = item.get('competition') or {}
    event_type_obj = item.get('eventType') or {}
    raw_runners = item.get('runners') or []
    runners = [
        {
            'selectionId': r.get('selectionId'),
            'runnerName': str(r.get('runnerName') or '').strip(),
            'handicap': r.get('handicap', 0),
            'sortPriority': r.get('sortPriority'),
        }
        for r in raw_runners
        if isinstance(r, dict)
    ]
    return {
        'marketId': str(item.get('marketId') or '').strip(),
        'marketName': str(item.get('marketName') or 'Match Odds').strip(),
        'provider': str(comp_obj.get('provider') or 'BETFAIR').strip(),
        'competitionId': str(comp_obj.get('id') or '').strip(),
        'competitionName': str(comp_obj.get('name') or '').strip(),
        'eventId': str(event_obj.get('id') or '').strip(),
        'eventName': str(event_obj.get('name') or '').strip(),
        'countryCode': str(event_obj.get('countryCode') or '').strip(),
        'timezone': str(event_obj.get('timezone') or 'GMT').strip(),
        'openDate': event_obj.get('openDate') or item.get('marketStartTime'),
        'marketStartTime': item.get('marketStartTime'),
        'sportId': str(event_type_obj.get('id') or '').strip(),
        'sportName': str(event_type_obj.get('name') or '').strip(),
        'totalMatched': float(item.get('totalMatched') or 0),
        'runners': runners,
    }


def normalize_odds_item(item: Dict[str, Any]) -> Dict[str, Any]:
    normalized_runners = []
    for r in item.get('runners') or []:
        if not isinstance(r, dict):
            continue
        ex = r.get('ex') or {}
        back = [
            {'price': float(o.get('price') or 0), 'size': float(o.get('size') or 0)}
            for o in (ex.get('availableToBack') or [])
            if isinstance(o, dict)
        ]
        lay = [
            {'price': float(o.get('price') or 0), 'size': float(o.get('size') or 0)}
            for o in (ex.get('availableToLay') or [])
            if isinstance(o, dict)
        ]
        normalized_runners.append(
            {
                'selectionId': r.get('selectionId'),
                'handicap': r.get('handicap', 0),
                'status': str(r.get('status') or 'ACTIVE'),
                'lastPriceTraded': r.get('lastPriceTraded'),
                'totalMatched': float(r.get('totalMatched') or 0),
                'availableToBack': back,
                'availableToLay': lay,
            }
        )
    return {
        'marketId': str(item.get('marketId') or '').strip(),
        'status': str(item.get('status') or 'UNKNOWN'),
        'inplay': bool(item.get('inplay', False)),
        'isMarketDataDelayed': bool(item.get('isMarketDataDelayed', False)),
        'complete': bool(item.get('complete', True)),
        'totalMatched': float(item.get('totalMatched') or 0),
        'totalAvailable': float(item.get('totalAvailable') or 0),
        'lastMatchTime': item.get('lastMatchTime'),
        'runners': normalized_runners,
    }


def normalize_bookmaker_fancy_payload(raw_data: Any) -> Dict[str, List[Dict[str, Any]]]:
    """
    Parse documented bookmakerFancy nested response:
    - Top response may have data: [{'success': true, 'data': [...]}] OR direct list of markets.
    Returns separated {'bookmaker': [...], 'fancy': [...]}.
    """
    blocks: List[Dict[str, Any]] = []
    candidates = raw_data.get('data') if isinstance(raw_data, dict) else raw_data
    if isinstance(candidates, list):
        for entry in candidates:
            if isinstance(entry, dict) and isinstance(entry.get('data'), list):
                blocks.extend(b for b in entry['data'] if isinstance(b, dict))
            elif isinstance(entry, dict):
                blocks.append(entry)

    bookmaker: List[Dict[str, Any]] = []
    fancy: List[Dict[str, Any]] = []

    for market_block in blocks:
        gtype = str(market_block.get('gtype') or '').strip().lower()
        mname = str(market_block.get('mname') or '').strip()
        sections = []
        for sec in market_block.get('section') or []:
            if not isinstance(sec, dict):
                continue
            odds_list = sec.get('odds') or []
            back_prices = [o for o in odds_list if isinstance(o, dict) and str(o.get('otype', '')).lower() == 'back' and float(o.get('odds') or 0) > 0]
            lay_prices = [o for o in odds_list if isinstance(o, dict) and str(o.get('otype', '')).lower() == 'lay' and float(o.get('odds') or 0) > 0]
            sections.append(
                {
                    'sid': sec.get('sid'),
                    'name': str(sec.get('nat') or '').strip(),
                    'status': str(sec.get('gstatus') or market_block.get('status') or '').strip(),
                    'min': float(sec.get('min') or market_block.get('min') or 0),
                    'max': float(sec.get('max') or market_block.get('max') or 0),
                    'remark': str(sec.get('rem') or '').strip(),
                    'back': back_prices,
                    'lay': lay_prices,
                }
            )
        normalized = {
            'gmid': market_block.get('gmid'),
            'mid': market_block.get('mid'),
            'name': mname or ('Bookmaker' if gtype != 'fancy' else 'Fancy'),
            'gtype': gtype,
            'status': str(market_block.get('status') or 'UNKNOWN'),
            'inplay': bool(market_block.get('iplay', False)),
            'min': float(market_block.get('min') or 0),
            'max': float(market_block.get('max') or 0),
            'remark': str(market_block.get('rem') or '').strip(),
            'sections': sections,
        }
        if gtype == 'fancy' or mname.lower() in ('normal', 'fancy', 'fancy1', 'oddeven', 'meter'):
            fancy.append(normalized)
        else:
            bookmaker.append(normalized)

    return {'bookmaker': bookmaker, 'fancy': fancy}


class BetfairVendorClient:
    """Secure, cached backend client for https://vendorapi.tresting.com/v3/."""

    CACHE_PREFIX = 'sports:betfair_vendor:v1'

    @classmethod
    def get_config(cls) -> Dict[str, Any]:
        return {
            'base_url': str(
                getattr(settings, 'BETFAIR_VENDOR_API_BASE_URL', 'https://vendorapi.tresting.com/v3')
                or 'https://vendorapi.tresting.com/v3'
            ).strip().rstrip('/'),
            'api_token': str(getattr(settings, 'BETFAIR_VENDOR_API_TOKEN', '') or '').strip(),
            'timeout_seconds': max(3, int(getattr(settings, 'BETFAIR_VENDOR_TIMEOUT_SECONDS', 10))),
            'cache_seconds': max(10, int(getattr(settings, 'BETFAIR_VENDOR_CACHE_SECONDS', 60))),
            'odds_cache_seconds': max(2, int(getattr(settings, 'BETFAIR_VENDOR_ODDS_CACHE_SECONDS', 10))),
        }

    @classmethod
    def _request_json(
        cls,
        endpoint: str,
        params: Optional[Dict[str, str]] = None,
        cache_ttl: Optional[int] = None,
        refresh: bool = False,
    ) -> Any:
        cfg = cls.get_config()
        clean_ep = endpoint.lstrip('/')
        query = urlencode({k: v for k, v in (params or {}).items() if v is not None and v != ''})
        url = f"{cfg['base_url']}/{clean_ep}{f'?{query}' if query else ''}"
        raw_suffix = query or 'default'
        if len(raw_suffix) > 120:
            raw_suffix = hashlib.md5(raw_suffix.encode('utf-8')).hexdigest()
        cache_key = f"{cls.CACHE_PREFIX}:{clean_ep}:{raw_suffix}"

        ttl = cfg['cache_seconds'] if cache_ttl is None else cache_ttl
        if not refresh and ttl > 0:
            cached = cache.get(cache_key)
            if cached is not None:
                return cached

        headers = {
            'Accept': 'application/json',
            'User-Agent': 'Mozilla/5.0 (compatible; Aura365Sports/1.0)',
        }
        if cfg['api_token']:
            headers['Authorization'] = f"Bearer {cfg['api_token']}"
            headers['x-api-key'] = cfg['api_token']

        req = Request(url, headers=headers, method='GET')
        try:
            with urlopen(req, timeout=cfg['timeout_seconds']) as resp:
                status_code = getattr(resp, 'status', 200)
                raw_body = resp.read().decode('utf-8')
        except HTTPError as exc:
            body_preview = exc.read().decode('utf-8', 'ignore')[:500]
            logger.warning(
                'Betfair vendor HTTP error endpoint=%s status=%s',
                clean_ep,
                exc.code,
            )
            parsed_err = None
            try:
                parsed_err = json.loads(body_preview)
            except ValueError:
                parsed_err = None

            if isinstance(parsed_err, dict):
                msg = str(parsed_err.get('message') or parsed_err.get('detail') or '')
                lower_msg = msg.lower()
                if 'not whitelisted' in lower_msg or 'whitelist' in lower_msg:
                    raise BetfairVendorError(
                        msg or 'Server IP is not whitelisted with the sports API provider.',
                        code='IP_NOT_WHITELISTED',
                        status_code=503,
                        details={'vendorStatus': exc.code},
                    ) from exc
                if exc.code == 403 and parsed_err.get('cloudflare_error'):
                    raise BetfairVendorError(
                        'Upstream Cloudflare security blocked the vendor API request.',
                        code='VENDOR_BLOCKED',
                        status_code=503,
                        details={'vendorStatus': exc.code},
                    ) from exc
            if exc.code == 429:
                raise BetfairVendorError(
                    'Sports vendor API rate limit exceeded. Please retry shortly.',
                    code='RATE_LIMITED',
                    status_code=429,
                ) from exc
            raise BetfairVendorError(
                f'Sports vendor API returned HTTP {exc.code}.',
                code='VENDOR_HTTP_ERROR',
                status_code=502,
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            logger.warning(
                'Betfair vendor network/timeout error endpoint=%s error=%s',
                clean_ep,
                type(exc).__name__,
            )
            raise BetfairVendorError(
                'Unable to reach sports vendor API (timeout or network failure).',
                code='VENDOR_NETWORK_ERROR',
                status_code=503,
            ) from exc

        try:
            payload = json.loads(raw_body)
        except ValueError as exc:
            logger.warning('Betfair vendor invalid JSON endpoint=%s', clean_ep)
            raise BetfairVendorError(
                'Invalid JSON received from sports vendor API.',
                code='VENDOR_INVALID_JSON',
                status_code=502,
            ) from exc

        if isinstance(payload, dict) and payload.get('error') is True:
            msg = str(payload.get('message') or 'Vendor API returned an error.')
            code = 'IP_NOT_WHITELISTED' if 'whitelist' in msg.lower() else 'VENDOR_API_ERROR'
            http_status = 503 if code == 'IP_NOT_WHITELISTED' else 502
            logger.warning('Betfair vendor API error payload endpoint=%s code=%s', clean_ep, code)
            raise BetfairVendorError(msg, code=code, status_code=http_status)

        logger.info('Betfair vendor OK endpoint=%s status=%s', clean_ep, status_code)
        if ttl > 0:
            cache.set(cache_key, payload, timeout=ttl)
        return payload

    @staticmethod
    def _extract_list(payload: Any) -> List[Dict[str, Any]]:
        if isinstance(payload, list):
            return [x for x in payload if isinstance(x, dict)]
        if isinstance(payload, dict):
            data = payload.get('data')
            if isinstance(data, list):
                return [x for x in data if isinstance(x, dict)]
        return []

    @classmethod
    def get_event_list(cls, refresh: bool = False) -> List[Dict[str, Any]]:
        """1. GET /eventList -> available sports."""
        raw = cls._request_json('eventList', refresh=refresh)
        items = cls._extract_list(raw)
        normalized = []
        for entry in items:
            et = entry.get('eventType') if isinstance(entry.get('eventType'), dict) else entry
            sport_id = str(et.get('id') or '').strip()
            sport_name = str(et.get('name') or '').strip()
            if not sport_id:
                continue
            normalized.append(
                {
                    'sportId': sport_id,
                    'name': sport_name,
                    'marketCount': int(entry.get('marketCount') or 0),
                }
            )
        return normalized

    @classmethod
    def resolve_sport(
        cls,
        aliases: Sequence[str],
        refresh: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Dynamically locate a sport entry from live eventList using lowercase aliases."""
        wanted = {a.strip().lower() for a in aliases if a.strip()}
        for item in cls.get_event_list(refresh=refresh):
            if str(item.get('name') or '').strip().lower() in wanted:
                return item
        return None

    @classmethod
    def get_series_list(cls, sport_id: str, refresh: bool = False) -> List[Dict[str, Any]]:
        """2. GET /seriesList?sportId=... -> tournaments & competitions."""
        clean_sport_id = validate_vendor_id(sport_id, 'sportId')
        raw = cls._request_json('seriesList', {'sportId': clean_sport_id}, refresh=refresh)
        items = cls._extract_list(raw)
        series = []
        for entry in items:
            comp = entry.get('competition') or {}
            comp_id = str(comp.get('id') or '').strip()
            comp_name = str(comp.get('name') or '').strip()
            if not comp_id:
                continue
            series.append(
                {
                    'competitionId': comp_id,
                    'name': comp_name,
                    'region': str(entry.get('competitionRegion') or '').strip(),
                    'marketCount': int(entry.get('marketCount') or 0),
                }
            )
        return series

    @classmethod
    def get_match_list(
        cls,
        sport_id: str,
        competition_id: str,
        refresh: bool = False,
    ) -> List[Dict[str, Any]]:
        """3. GET /matchList?sportId=...&competitionId=... -> matches."""
        clean_sport_id = validate_vendor_id(sport_id, 'sportId')
        clean_comp_id = validate_vendor_id(competition_id, 'competitionId')
        raw = cls._request_json(
            'matchList',
            {'sportId': clean_sport_id, 'competitionId': clean_comp_id},
            refresh=refresh,
        )
        items = cls._extract_list(raw)
        matches = []
        for entry in items:
            ev = entry.get('event') or {}
            ev_id = str(ev.get('id') or '').strip()
            ev_name = str(ev.get('name') or '').strip()
            if not ev_id:
                continue
            home_team, away_team = split_match_teams(ev_name)
            matches.append(
                {
                    'eventId': ev_id,
                    'name': ev_name,
                    'homeTeam': home_team,
                    'awayTeam': away_team,
                    'countryCode': str(ev.get('countryCode') or '').strip(),
                    'timezone': str(ev.get('timezone') or 'GMT').strip(),
                    'openDate': ev.get('openDate'),
                    'isPremiumActive': str(entry.get('isPremiumActive') or ''),
                    'marketCount': int(entry.get('marketCount') or 0),
                }
            )
        return matches

    @classmethod
    def get_market_list(cls, event_id: str, refresh: bool = False) -> List[Dict[str, Any]]:
        """4. GET /marketList?eventId=... -> match markets & runners."""
        clean_event_id = validate_vendor_id(event_id, 'eventId')
        raw = cls._request_json('marketList', {'eventId': clean_event_id}, refresh=refresh)
        return [normalize_market_item(item) for item in cls._extract_list(raw) if item.get('marketId')]

    @classmethod
    def get_betfair_odds(
        cls,
        market_ids: Sequence[str],
        refresh: bool = False,
    ) -> List[Dict[str, Any]]:
        """5. GET /betfairOdds?marketIds=... -> back & lay odds (chunked by max 10 IDs per vendor limit)."""
        clean_ids = [validate_vendor_id(mid, 'marketId') for mid in market_ids if str(mid or '').strip()]
        if not clean_ids:
            return []
        ttl = cls.get_config()['odds_cache_seconds']
        chunks = [clean_ids[i:i + 10] for i in range(0, min(len(clean_ids), 30), 10)]

        def _fetch_chunk(chunk: List[str]) -> List[Dict[str, Any]]:
            raw = cls._request_json(
                'betfairOdds',
                {'marketIds': ','.join(chunk)},
                cache_ttl=ttl,
                refresh=refresh,
            )
            return [normalize_odds_item(item) for item in cls._extract_list(raw) if item.get('marketId')]

        if len(chunks) == 1:
            return _fetch_chunk(chunks[0])

        merged: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=len(chunks)) as pool:
            for res in pool.map(_fetch_chunk, chunks):
                merged.extend(res)
        return merged

    @classmethod
    def get_bookmaker_fancy(cls, event_id: str, refresh: bool = False) -> Dict[str, List[Dict[str, Any]]]:
        """6. GET /bookmakerFancy?eventId=... -> bookmaker and fancy markets."""
        clean_event_id = validate_vendor_id(event_id, 'eventId')
        ttl = cls.get_config()['odds_cache_seconds']
        raw = cls._request_json(
            'bookmakerFancy',
            {'eventId': clean_event_id},
            cache_ttl=ttl,
            refresh=refresh,
        )
        return normalize_bookmaker_fancy_payload(raw)

    @classmethod
    def get_betfair_results(
        cls,
        market_ids: Sequence[str],
        refresh: bool = False,
    ) -> List[Dict[str, Any]]:
        """7. GET /betfairResults?marketIds=... -> settled market winners (chunked by max 10 IDs)."""
        clean_ids = [validate_vendor_id(mid, 'marketId') for mid in market_ids if str(mid or '').strip()]
        if not clean_ids:
            return []
        chunks = [clean_ids[i:i + 10] for i in range(0, min(len(clean_ids), 30), 10)]
        results = []
        for chunk in chunks:
            raw = cls._request_json(
                'betfairResults',
                {'marketIds': ','.join(chunk)},
                refresh=refresh,
            )
            for entry in cls._extract_list(raw):
                results.append(
                    {
                        'marketId': str(entry.get('marketId') or '').strip(),
                        'eventId': str(entry.get('eventId') or '').strip(),
                        'marketType': str(entry.get('marketType') or '').strip(),
                        'winnerSelectionId': entry.get('winnerSelectionId'),
                        'status': bool(entry.get('status', False)),
                        'isRefund': bool(entry.get('isRefund', False)),
                        'sport': str(entry.get('sport') or '').strip(),
                    }
                )
        return results

    @classmethod
    def get_fancy_result(cls, event_id: str, refresh: bool = False) -> List[Dict[str, Any]]:
        """8. GET /fancyResult?eventId=... -> fancy market settlement results."""
        clean_event_id = validate_vendor_id(event_id, 'eventId')
        raw = cls._request_json('fancyResult', {'eventId': clean_event_id}, refresh=refresh)
        results = []
        for entry in cls._extract_list(raw):
            results.append(
                {
                    'id': str(entry.get('_id') or '').strip(),
                    'eventId': str(entry.get('eventId') or '').strip(),
                    'marketId': str(entry.get('marketId') or '').strip(),
                    'selectionId': str(entry.get('selectionId') or '').strip(),
                    'fancyName': str(entry.get('fancyName') or '').strip(),
                    'fancyType': str(entry.get('fancyType') or '').strip(),
                    'decisionRun': entry.get('decisionRun'),
                    'isCancel': bool(entry.get('isCancel', False)),
                    'isDeclare': bool(entry.get('isDeclare', False)),
                    'isPartiallyDeclare': bool(entry.get('isPartiallyDeclare', False)),
                    'isRollback': bool(entry.get('isRollback', False)),
                    'rollbackReason': str(entry.get('rollbackReason') or '').strip(),
                    'status': str(entry.get('status') or '').strip(),
                    'updatedAt': entry.get('updatedAt'),
                }
            )
        return results

    @classmethod
    def fetch_matches_across_series(
        cls,
        sport_id: str,
        competition_id: str = '',
        tournament_filter: str = '',
        max_series: int = 8,
        refresh: bool = False,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Fetch competitions (`seriesList`) and aggregate matches (`matchList`) safely."""
        all_series = cls.get_series_list(sport_id, refresh=refresh)
        if competition_id:
            target_series = [s for s in all_series if s['competitionId'] == competition_id]
            if not target_series:
                target_series = [{'competitionId': competition_id, 'name': '', 'region': '', 'marketCount': 0}]
        elif tournament_filter:
            tf = tournament_filter.strip().lower()
            target_series = [s for s in all_series if tf in s['name'].lower()][:max_series]
        else:
            target_series = all_series[:max_series]

        matches: List[Dict[str, Any]] = []
        seen_event_ids = set()

        def _load_one(comp: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
            return comp, cls.get_match_list(sport_id, comp['competitionId'], refresh=refresh)

        if target_series:
            with ThreadPoolExecutor(max_workers=min(4, len(target_series))) as pool:
                futures = [pool.submit(_load_one, comp) for comp in target_series]
                for fut in as_completed(futures):
                    try:
                        comp, comp_matches = fut.result()
                    except BetfairVendorError as exc:
                        if exc.code in ('IP_NOT_WHITELISTED', 'VENDOR_BLOCKED'):
                            raise
                        continue
                    for m in comp_matches:
                        if m['eventId'] in seen_event_ids:
                            continue
                        seen_event_ids.add(m['eventId'])
                        matches.append(
                            {
                                **m,
                                'competitionId': comp['competitionId'],
                                'competitionName': comp['name'],
                                'competitionRegion': comp.get('region', ''),
                            }
                        )

        return all_series, matches

    @classmethod
    def fetch_event_markets_and_results(
        cls,
        event_id: str,
        refresh: bool = False,
    ) -> Dict[str, Any]:
        """Shared helper to fetch marketList + betfairOdds + betfairResults for an event."""
        markets = cls.get_market_list(event_id, refresh=refresh)
        market_ids = [m['marketId'] for m in markets if m.get('marketId')]

        odds_by_market: Dict[str, Dict[str, Any]] = {}
        results_by_market: Dict[str, Dict[str, Any]] = {}
        warnings: List[str] = []

        if market_ids:
            try:
                for odds_item in cls.get_betfair_odds(market_ids, refresh=refresh):
                    odds_by_market[odds_item['marketId']] = odds_item
            except BetfairVendorError as exc:
                warnings.append(f'betfairOdds unavailable: {exc.message}')

            try:
                for res_item in cls.get_betfair_results(market_ids, refresh=refresh):
                    results_by_market[res_item['marketId']] = res_item
            except BetfairVendorError as exc:
                warnings.append(f'betfairResults unavailable: {exc.message}')

        merged_markets: List[Dict[str, Any]] = []
        is_inplay = False
        for m in markets:
            odds = odds_by_market.get(m['marketId'])
            result = results_by_market.get(m['marketId'])
            if odds and odds.get('inplay'):
                is_inplay = True
            odds_runners = {str(r.get('selectionId')): r for r in (odds or {}).get('runners', [])}
            runners = [
                {
                    **runner,
                    'status': (odds_runners.get(str(runner.get('selectionId'))) or {}).get('status', 'ACTIVE'),
                    'availableToBack': (odds_runners.get(str(runner.get('selectionId'))) or {}).get('availableToBack', []),
                    'availableToLay': (odds_runners.get(str(runner.get('selectionId'))) or {}).get('availableToLay', []),
                    'lastPriceTraded': (odds_runners.get(str(runner.get('selectionId'))) or {}).get('lastPriceTraded'),
                }
                for runner in m.get('runners', [])
            ]
            merged_markets.append(
                {
                    **m,
                    'marketStatus': (odds or {}).get('status', 'CLOSED' if result else 'OPEN'),
                    'inplay': bool((odds or {}).get('inplay', False)),
                    'totalAvailable': float((odds or {}).get('totalAvailable') or 0),
                    'runners': runners,
                    'result': result,
                }
            )

        primary = markets[0] if markets else {}
        return {
            'primary': primary,
            'markets': merged_markets,
            'results': list(results_by_market.values()),
            'is_inplay': is_inplay,
            'has_results': bool(results_by_market),
            'warnings': warnings,
        }

