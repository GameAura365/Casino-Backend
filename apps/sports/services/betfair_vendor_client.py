"""
Reusable Betfair Vendor Sports & Racing API Client (https://vendorapi.tresting.com/v3/).

Implements all 12 endpoints documented in BETFAIR API DOCUMENT:
1.  eventList         - retrieve available sports
2.  seriesList        - retrieve tournaments / competitions for a sportId
3.  matchList         - retrieve matches for a sportId + competitionId
4.  marketList        - retrieve match markets and runners for an eventId
5.  betfairOdds       - retrieve available back & lay odds for marketIds
6.  bookmakerFancy    - retrieve bookmaker and fancy markets for an eventId
7.  betfairResults    - retrieve match/market settlement results for marketIds
8.  fancyResult       - retrieve fancy market results for an eventId
9.  racingSeriesList  - retrieve racing competitions (sportId 7=Horse Racing, 4339=Greyhound)
10. racingMatchList   - retrieve racing meetings for sportId + competitionId
11. racingMarketList  - retrieve race markets & rich runner metadata for eventId
12. betfairRacingOdds - retrieve back & lay odds for a racing marketId

Zero sample IDs are hardcoded for production requests. Credentials/tokens (if any)
come exclusively from Django settings / environment variables and are never logged.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import http.client
import json
import logging
from queue import Empty, Full, LifoQueue
import re
import socket
import ssl
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import AbstractHTTPHandler, HTTPSHandler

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


def _connect_ipv4(host: str, port: int, timeout: Any) -> socket.socket:
    """Connect a TCP socket strictly over AF_INET without mutating global socket."""
    last_err = None
    for res in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM):
        af, socktype, proto, _, sa = res
        sock = None
        try:
            sock = socket.socket(af, socktype, proto)
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                sock.settimeout(timeout)
            sock.connect(sa)
            return sock
        except OSError as exc:
            last_err = exc
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
    if last_err is not None:
        raise last_err
    raise OSError(f'Unable to resolve IPv4 address for {host}')


class _IPv4HTTPConnection(http.client.HTTPConnection):
    """Thread-safe HTTPConnection forcing AF_INET resolution."""

    def connect(self):
        self.sock = _connect_ipv4(self.host, self.port, self.timeout)


class _IPv4HTTPSConnection(http.client.HTTPSConnection):
    """Thread-safe HTTPSConnection forcing AF_INET resolution without mutating global socket."""

    def connect(self):
        raw_sock = _connect_ipv4(self.host, self.port, self.timeout)
        self.sock = self._context.wrap_socket(raw_sock, server_hostname=self.host)


class _IPv4HTTPSHandler(HTTPSHandler):
    def https_open(self, req):
        return self.do_open(
            lambda host, **kwargs: _IPv4HTTPSConnection(
                host,
                context=ssl.create_default_context(),
                **kwargs,
            ),
            req,
        )


class _VendorConnectionPool:
    """Keep-alive HTTPS connection pool for the vendor host.

    A single sports board load issues 5-9 upstream calls; reusing TLS connections
    avoids a full DNS + TCP + TLS handshake for every call (typically 150-300ms
    each) and cuts response time substantially on cache misses.
    """

    def __init__(self, max_per_host: int = 16):
        self._max_per_host = max_per_host
        self._lock = threading.Lock()
        self._pools: Dict[Tuple[str, int], LifoQueue] = {}

    def _queue_for(self, scheme: str, host: str, port: int) -> LifoQueue:
        key = (scheme, host, port)
        with self._lock:
            q = self._pools.get(key)
            if q is None:
                q = LifoQueue(maxsize=self._max_per_host)
                self._pools[key] = q
            return q

    @staticmethod
    def _new_connection(scheme: str, host: str, port: int, timeout: int, force_ipv4: bool):
        if scheme == 'http':
            if force_ipv4:
                return _IPv4HTTPConnection(host, port, timeout=timeout)
            return http.client.HTTPConnection(host, port, timeout=timeout)
        if force_ipv4:
            return _IPv4HTTPSConnection(host, port, timeout=timeout)
        return http.client.HTTPSConnection(host, port, timeout=timeout)

    def request(
        self,
        url: str,
        *,
        headers: Dict[str, str],
        timeout: int,
        force_ipv4: bool,
    ) -> Tuple[int, bytes]:
        parsed = urlparse(url)
        scheme = (parsed.scheme or 'https').lower()
        host = parsed.hostname or ''
        port = parsed.port or (443 if scheme == 'https' else 80)
        path = parsed.path or '/'
        if parsed.query:
            path = f'{path}?{parsed.query}'
        q = self._queue_for(scheme, host, port)

        conn = None
        try:
            conn = q.get_nowait()
        except Empty:
            pass
        if conn is not None and conn.sock is None:
            conn.close()
            conn = None
        if conn is None:
            conn = self._new_connection(scheme, host, port, timeout, force_ipv4)
            conn.connect()

        req_headers = dict(headers)
        req_headers.setdefault('Host', parsed.netloc)
        req_headers['Connection'] = 'keep-alive'
        try:
            conn.request('GET', path, headers=req_headers)
            resp = conn.getresponse()
            body = resp.read()
            status = resp.status
            keep_alive = getattr(resp, 'will_close', True) is False
            resp.close()
            if keep_alive and conn.sock is not None:
                try:
                    q.put_nowait(conn)
                    conn = None
                except Full:
                    pass
            return status, body
        except (OSError, http.client.HTTPException) as exc:
            raise URLError(f'{type(exc).__name__}: {exc}') from exc
        finally:
            if conn is not None:
                conn.close()


_VENDOR_POOL = _VendorConnectionPool()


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
    """Extract clean Home vs Away labels without inventing fake Team B placeholders."""
    raw = str(match_name or '').strip()
    for sep in (' vs ', ' v ', ' VS ', ' V '):
        if sep in raw:
            parts = raw.split(sep, 1)
            return (parts[0].strip() or raw)[:150], parts[1].strip()[:150]

    if runners and len(runners) >= 2:
        r0 = str(runners[0].get('runnerName') or runners[0].get('name') or '').strip()
        r1 = str(runners[1].get('runnerName') or runners[1].get('name') or '').strip()
        if r0 and r1:
            return r0[:150], r1[:150]

    return (raw or 'Match')[:150], ''


def normalize_market_item(item: Dict[str, Any]) -> Dict[str, Any]:
    event_obj = item.get('event') or {}
    comp_obj = item.get('competition') or {}
    event_type_obj = item.get('eventType') or {}
    raw_runners = item.get('runners') or []
    runners = []
    for r in raw_runners:
        if not isinstance(r, dict):
            continue
        meta = r.get('metadata') if isinstance(r.get('metadata'), dict) else {}
        runner_entry: Dict[str, Any] = {
            'selectionId': r.get('selectionId'),
            'runnerName': str(r.get('runnerName') or '').strip(),
            'handicap': r.get('handicap', 0),
            'sortPriority': r.get('sortPriority'),
        }
        if meta:
            runner_entry['metadata'] = {
                'clothNumber': meta.get('CLOTH_NUMBER_ALPHA') or meta.get('runnerId') or '',
                'stallDraw': meta.get('STALL_DRAW') or '',
                'jockey': meta.get('JOCKEY_NAME') or '',
                'trainer': meta.get('TRAINER_NAME') or '',
                'age': meta.get('AGE') or '',
                'weight': meta.get('WEIGHT_VALUE') or '',
                'weightUnits': meta.get('WEIGHT_UNITS') or '',
                'form': meta.get('FORM') or '',
                'sire': meta.get('SIRE_NAME') or '',
                'dam': meta.get('DAM_NAME') or '',
                'owner': meta.get('OWNER_NAME') or '',
                'coloursDescription': meta.get('COLOURS_DESCRIPTION') or '',
                'coloursFilename': meta.get('COLOURS_FILENAME') or '',
                'officialRating': meta.get('OFFICIAL_RATING'),
            }
        runners.append(runner_entry)

    return {
        'marketId': str(item.get('marketId') or '').strip(),
        'marketName': str(item.get('marketName') or 'Match Odds').strip(),
        'provider': str(item.get('provider') or comp_obj.get('provider') or 'BETFAIR').strip(),
        'competitionId': str(comp_obj.get('id') or '').strip(),
        'competitionName': str(comp_obj.get('name') or '').strip(),
        'eventId': str(event_obj.get('id') or '').strip(),
        'eventName': str(event_obj.get('name') or '').strip(),
        'venue': str(event_obj.get('venue') or '').strip(),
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
        entry: Dict[str, Any] = {
            'selectionId': r.get('selectionId'),
            'handicap': r.get('handicap', 0),
            'status': str(r.get('status') or 'ACTIVE'),
            'lastPriceTraded': r.get('lastPriceTraded'),
            'totalMatched': float(r.get('totalMatched') or 0),
            'availableToBack': back,
            'availableToLay': lay,
        }
        if r.get('adjustmentFactor') is not None:
            entry['adjustmentFactor'] = r.get('adjustmentFactor')
        normalized_runners.append(entry)
    return {
        'marketId': str(item.get('marketId') or '').strip(),
        'status': str(item.get('status') or 'UNKNOWN'),
        'inplay': bool(item.get('inplay', False)),
        'isMarketDataDelayed': bool(item.get('isMarketDataDelayed', False)),
        'complete': bool(item.get('complete', True)),
        'numberOfWinners': int(item.get('numberOfWinners') or 1),
        'numberOfRunners': int(item.get('numberOfRunners') or len(normalized_runners)),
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
            back_prices = [
                o for o in odds_list
                if isinstance(o, dict) and str(o.get('otype', '')).lower() == 'back' and float(o.get('odds') or 0) > 0
            ]
            lay_prices = [
                o for o in odds_list
                if isinstance(o, dict) and str(o.get('otype', '')).lower() == 'lay' and float(o.get('odds') or 0) > 0
            ]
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

    CACHE_PREFIX = 'sports:betfair_vendor:v2'

    @classmethod
    def get_config(cls) -> Dict[str, Any]:
        return {
            'enabled': bool(getattr(settings, 'BETFAIR_VENDOR_ENABLED', True)),
            'base_url': str(
                getattr(settings, 'BETFAIR_VENDOR_API_BASE_URL', 'https://vendorapi.tresting.com/v3')
                or 'https://vendorapi.tresting.com/v3'
            ).strip().rstrip('/'),
            'fancy_result_url': str(
                getattr(
                    settings,
                    'BETFAIR_FANCY_RESULT_URL',
                    'http://172.105.54.97:7010/api/new/fancyResultData',
                )
                or ''
            ).strip().rstrip('/'),
            'api_token': str(getattr(settings, 'BETFAIR_VENDOR_API_TOKEN', '') or '').strip(),
            'timeout_seconds': max(3, int(getattr(settings, 'BETFAIR_VENDOR_TIMEOUT_SECONDS', 10))),
            'cache_seconds': max(5, int(getattr(settings, 'BETFAIR_VENDOR_CACHE_SECONDS', 60))),
            'odds_cache_seconds': max(2, int(getattr(settings, 'BETFAIR_VENDOR_ODDS_CACHE_SECONDS', 10))),
            'force_ipv4': bool(getattr(settings, 'BETFAIR_VENDOR_FORCE_IPV4', True)),
        }

    @classmethod
    def _raise_for_vendor_status(cls, status_code: int, err_body: str, clean_ep: str):
        logger.warning(
            'Betfair vendor HTTP error endpoint=%s status=%s',
            clean_ep,
            status_code,
        )
        if status_code in (400, 401, 403):
            try:
                err_json = json.loads(err_body)
            except ValueError:
                err_json = {}
            msg = str(err_json.get('message') or err_body or f'Vendor HTTP {status_code}')
            if 'whitelist' in msg.lower():
                raise BetfairVendorError(
                    msg,
                    code='IP_NOT_WHITELISTED',
                    status_code=503,
                    details={'vendorStatus': status_code},
                )
            if status_code in (401, 403):
                raise BetfairVendorError(
                    msg,
                    code='VENDOR_BLOCKED',
                    status_code=503,
                    details={'vendorStatus': status_code},
                )
        if status_code == 429:
            raise BetfairVendorError(
                'Sports vendor API rate limit exceeded. Please retry shortly.',
                code='RATE_LIMITED',
                status_code=429,
            )
        raise BetfairVendorError(
            f'Sports vendor API returned HTTP {status_code}.',
            code='VENDOR_HTTP_ERROR',
            status_code=502,
        )

    @classmethod
    def _request_json(
        cls,
        endpoint: str,
        params: Optional[Dict[str, str]] = None,
        cache_ttl: Optional[int] = None,
        refresh: bool = False,
        *,
        full_url: Optional[str] = None,
    ) -> Any:
        cfg = cls.get_config()
        clean_ep = endpoint.lstrip('/')
        query = urlencode({k: v for k, v in (params or {}).items() if v is not None and v != ''})
        base_target = full_url.rstrip('/') if full_url else f"{cfg['base_url']}/{clean_ep}"
        url = f"{base_target}{f'?{query}' if query else ''}"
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

        try:
            status_code, raw_bytes = _VENDOR_POOL.request(
                url,
                headers=headers,
                timeout=cfg['timeout_seconds'],
                force_ipv4=cfg['force_ipv4'],
            )
            raw_body = raw_bytes.decode('utf-8', errors='replace')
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

        if status_code < 200 or status_code >= 300:
            cls._raise_for_vendor_status(status_code, raw_body, clean_ep)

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
            for key in ('data', 'result', 'results', 'fancyResult', 'fancyResults'):
                val = payload.get(key)
                if isinstance(val, list):
                    return [x for x in val if isinstance(x, dict)]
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
        return cls._normalize_series_items(cls._extract_list(raw))

    @classmethod
    def get_racing_series_list(cls, sport_id: str, refresh: bool = False) -> List[Dict[str, Any]]:
        """9. GET /racingSeriesList?sportId=... -> Horse Racing (7) / Greyhound (4339) venues."""
        clean_sport_id = validate_vendor_id(sport_id, 'sportId')
        raw = cls._request_json('racingSeriesList', {'sportId': clean_sport_id}, refresh=refresh)
        return cls._normalize_series_items(cls._extract_list(raw))

    @staticmethod
    def _normalize_series_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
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
        return cls._normalize_match_items(cls._extract_list(raw))

    @classmethod
    def get_racing_match_list(
        cls,
        sport_id: str,
        competition_id: str,
        refresh: bool = False,
    ) -> List[Dict[str, Any]]:
        """10. GET /racingMatchList?sportId=...&competitionId=... -> race meetings."""
        clean_sport_id = validate_vendor_id(sport_id, 'sportId')
        clean_comp_id = validate_vendor_id(competition_id, 'competitionId')
        raw = cls._request_json(
            'racingMatchList',
            {'sportId': clean_sport_id, 'competitionId': clean_comp_id},
            refresh=refresh,
        )
        return cls._normalize_match_items(cls._extract_list(raw))

    @staticmethod
    def _normalize_match_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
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
                    'venue': str(ev.get('venue') or '').strip(),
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
    def get_racing_market_list(cls, event_id: str, refresh: bool = False) -> List[Dict[str, Any]]:
        """11. GET /racingMarketList?eventId=... -> race markets & runner metadata."""
        clean_event_id = validate_vendor_id(event_id, 'eventId')
        raw = cls._request_json('racingMarketList', {'eventId': clean_event_id}, refresh=refresh)
        return [normalize_market_item(item) for item in cls._extract_list(raw) if item.get('marketId')]

    @classmethod
    def get_betfair_odds(
        cls,
        market_ids: Sequence[str],
        refresh: bool = False,
    ) -> List[Dict[str, Any]]:
        """5. GET /betfairOdds?marketIds=... -> back & lay odds (chunked by max 10 IDs)."""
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
    def get_betfair_racing_odds(
        cls,
        market_id: str,
        refresh: bool = False,
    ) -> List[Dict[str, Any]]:
        """12. GET /betfairRacingOdds?marketId=... -> racing back & lay odds."""
        clean_id = validate_vendor_id(market_id, 'marketId')
        ttl = cls.get_config()['odds_cache_seconds']
        raw = cls._request_json(
            'betfairRacingOdds',
            {'marketId': clean_id},
            cache_ttl=ttl,
            refresh=refresh,
        )
        return [normalize_odds_item(item) for item in cls._extract_list(raw) if item.get('marketId')]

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
                        'winnerSelectionId': str(entry.get('winnerSelectionId') or '').strip(),
                        'status': bool(entry.get('status', False)),
                        'isRefund': bool(entry.get('isRefund', False)),
                        'sport': str(entry.get('sport') or '').strip(),
                    }
                )
        return results

    @classmethod
    def get_fancy_result(cls, event_id: str, refresh: bool = False) -> List[Dict[str, Any]]:
        """
        8. Retrieve fancy market settlement results for an event.
        Uses BETFAIR_FANCY_RESULT_URL (`?eventid=<eventId>`) when configured,
        falling back to `fancyResult?eventId=<eventId>` on BETFAIR_VENDOR_API_BASE_URL.
        """
        clean_event_id = validate_vendor_id(event_id, 'eventId')
        fancy_url = cls.get_config().get('fancy_result_url') or ''
        if fancy_url:
            raw = cls._request_json(
                'fancyResultData',
                {'eventid': clean_event_id},
                refresh=refresh,
                full_url=fancy_url,
            )
        else:
            raw = cls._request_json('fancyResult', {'eventId': clean_event_id}, refresh=refresh)

        items = cls._extract_list(raw)
        normalized = []
        for entry in items:
            status_val = str(entry.get('status') or '').strip()
            status_low = status_val.lower()
            is_cancel = bool(
                entry.get('isCancel')
                or entry.get('isCanceled')
                or entry.get('isCancelled')
                or status_low in ('cancel', 'canceled', 'cancelled', 'abandoned', 'refund')
            )
            decision_run = entry.get('decisionRun')
            if decision_run in (None, ''):
                for alt_key in ('result', 'decision', 'decision_run', 'score', 'runs'):
                    if entry.get(alt_key) not in (None, ''):
                        decision_run = entry.get(alt_key)
                        break

            if 'isDeclare' in entry or 'isDeclared' in entry:
                is_declare = bool(entry.get('isDeclare') or entry.get('isDeclared'))
            else:
                is_declare = (decision_run not in (None, '')) and not is_cancel

            normalized.append(
                {
                    'id': str(entry.get('_id') or entry.get('id') or '').strip(),
                    'eventId': str(entry.get('eventId') or entry.get('eventid') or clean_event_id).strip(),
                    'marketId': str(entry.get('marketId') or entry.get('mid') or entry.get('market_id') or '').strip(),
                    'selectionId': str(
                        entry.get('selectionId')
                        or entry.get('sid')
                        or entry.get('selection_id')
                        or entry.get('fancyId')
                        or ''
                    ).strip(),
                    'fancyName': str(
                        entry.get('fancyName')
                        or entry.get('nat')
                        or entry.get('runnerName')
                        or entry.get('name')
                        or entry.get('title')
                        or ''
                    ).strip(),
                    'fancyType': str(entry.get('fancyType') or entry.get('gtype') or entry.get('type') or '').strip(),
                    'decisionRun': decision_run,
                    'isCancel': is_cancel,
                    'isDeclare': is_declare,
                    'isPartiallyDeclare': bool(entry.get('isPartiallyDeclare', False)),
                    'isRollback': bool(entry.get('isRollback', False)),
                    'rollbackReason': str(entry.get('rollbackReason') or '').strip(),
                    'status': status_val or ('cancelled' if is_cancel else ('declared' if is_declare else 'pending')),
                    'updatedAt': entry.get('updatedAt'),
                }
            )
        return normalized

    @classmethod
    def fetch_matches_for_sport(
        cls,
        sport_id: str,
        *,
        competition_id: str = '',
        tournament_filter: str = '',
        max_series: int = 8,
        is_racing: bool = False,
        refresh: bool = False,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Load competitions & matches in parallel for either regular sports or racing."""
        all_series = (
            cls.get_racing_series_list(sport_id, refresh=refresh)
            if is_racing
            else cls.get_series_list(sport_id, refresh=refresh)
        )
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
            fn = cls.get_racing_match_list if is_racing else cls.get_match_list
            return comp, fn(sport_id, comp['competitionId'], refresh=refresh)

        if target_series:
            with ThreadPoolExecutor(max_workers=min(8, len(target_series))) as pool:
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

    @staticmethod
    def _load_odds(
        market_ids: Sequence[str],
        *,
        is_racing: bool,
        refresh: bool,
    ) -> Dict[str, Dict[str, Any]]:
        odds_by_market: Dict[str, Dict[str, Any]] = {}
        if not market_ids:
            return odds_by_market
        if is_racing:
            # Fetch betfairRacingOdds?marketId=... for up to 10 race markets in parallel
            target_ids = list(market_ids[:10])
            max_workers = min(6, len(target_ids))
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                for odds_list in pool.map(
                    lambda mid: BetfairVendorClient.get_betfair_racing_odds(mid, refresh=refresh),
                    target_ids,
                ):
                    for odds_item in odds_list:
                        odds_by_market[odds_item['marketId']] = odds_item
        else:
            for odds_item in BetfairVendorClient.get_betfair_odds(list(market_ids), refresh=refresh):
                odds_by_market[odds_item['marketId']] = odds_item
        return odds_by_market

    @staticmethod
    def _merge_market_bundles(
        markets: Sequence[Dict[str, Any]],
        odds_by_market: Dict[str, Dict[str, Any]],
        results_by_market: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        merged_markets: List[Dict[str, Any]] = []
        is_inplay = False
        for m in markets:
            odds = odds_by_market.get(m['marketId'])
            result = results_by_market.get(m['marketId'])
            if odds and odds.get('inplay'):
                is_inplay = True
            odds_runners = {str(r.get('selectionId')): r for r in (odds or {}).get('runners', [])}
            runners = []
            for runner in m.get('runners', []):
                orun = odds_runners.get(str(runner.get('selectionId'))) or {}
                merged_runner = {
                    **runner,
                    'status': orun.get('status', 'ACTIVE'),
                    'availableToBack': orun.get('availableToBack', []),
                    'availableToLay': orun.get('availableToLay', []),
                    'lastPriceTraded': orun.get('lastPriceTraded'),
                }
                if orun.get('adjustmentFactor') is not None:
                    merged_runner['adjustmentFactor'] = orun.get('adjustmentFactor')
                runners.append(merged_runner)

            merged_markets.append(
                {
                    **m,
                    'marketStatus': (odds or {}).get('status', 'CLOSED' if result else 'OPEN'),
                    'inplay': bool((odds or {}).get('inplay', False)),
                    'totalMatched': float((odds or {}).get('totalMatched') or m.get('totalMatched') or 0),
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
        }

    @classmethod
    def fetch_event_markets_and_results(
        cls,
        event_id: str,
        *,
        is_racing: bool = False,
        refresh: bool = False,
    ) -> Dict[str, Any]:
        """Fetch markets, odds (betfairOdds or betfairRacingOdds), and settled results."""
        markets = (
            cls.get_racing_market_list(event_id, refresh=refresh)
            if is_racing
            else cls.get_market_list(event_id, refresh=refresh)
        )
        market_ids = [m['marketId'] for m in markets if m.get('marketId')]
        warnings: List[str] = []
        odds_by_market: Dict[str, Dict[str, Any]] = {}
        results_by_market: Dict[str, Dict[str, Any]] = {}

        if market_ids:
            try:
                odds_by_market = cls._load_odds(market_ids, is_racing=is_racing, refresh=refresh)
            except BetfairVendorError as exc:
                warnings.append(f"{'betfairRacingOdds' if is_racing else 'betfairOdds'} unavailable: {exc.message}")
            try:
                for res_item in cls.get_betfair_results(market_ids, refresh=refresh):
                    results_by_market[res_item['marketId']] = res_item
            except BetfairVendorError as exc:
                warnings.append(f'betfairResults unavailable: {exc.message}')

        return {
            **cls._merge_market_bundles(markets, odds_by_market, results_by_market),
            'warnings': warnings,
        }

    @classmethod
    def fetch_event_bundle(
        cls,
        event_id: str,
        *,
        is_racing: bool = False,
        include_fancy: bool = False,
        refresh: bool = False,
    ) -> Dict[str, Any]:
        """Fetch markets + odds + results + fancy in 2 parallel waves instead of 5 serial calls."""
        markets = (
            cls.get_racing_market_list(event_id, refresh=refresh)
            if is_racing
            else cls.get_market_list(event_id, refresh=refresh)
        )
        market_ids = [m['marketId'] for m in markets if m.get('marketId')]
        warnings: List[str] = []
        odds_by_market: Dict[str, Dict[str, Any]] = {}
        results_by_market: Dict[str, Dict[str, Any]] = {}
        bookmaker: List[Dict[str, Any]] = []
        fancy: List[Dict[str, Any]] = []
        fancy_results: List[Dict[str, Any]] = []

        def _safe_odds():
            nonlocal odds_by_market
            try:
                odds_by_market = cls._load_odds(market_ids, is_racing=is_racing, refresh=refresh)
            except BetfairVendorError as exc:
                warnings.append(
                    f"{'betfairRacingOdds' if is_racing else 'betfairOdds'} unavailable: {exc.message}"
                )

        def _safe_results():
            nonlocal results_by_market
            if not market_ids:
                return
            try:
                for res_item in cls.get_betfair_results(market_ids, refresh=refresh):
                    results_by_market[res_item['marketId']] = res_item
            except BetfairVendorError as exc:
                warnings.append(f'betfairResults unavailable: {exc.message}')

        def _safe_bookmaker_fancy():
            nonlocal bookmaker, fancy
            try:
                bf = cls.get_bookmaker_fancy(event_id, refresh=refresh)
                bookmaker = bf.get('bookmaker', [])
                fancy = bf.get('fancy', [])
            except BetfairVendorError:
                # Some upcoming/outright markets do not publish bookmaker/fancy feeds yet.
                bookmaker = []
                fancy = []

        def _safe_fancy_result():
            nonlocal fancy_results
            try:
                fancy_results = cls.get_fancy_result(event_id, refresh=refresh)
            except BetfairVendorError:
                # Vendor returns HTTP 400 when no fancy outcomes have been declared yet.
                fancy_results = []

        jobs = [_safe_odds, _safe_results]
        if include_fancy:
            jobs.extend([_safe_bookmaker_fancy, _safe_fancy_result])

        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            futures = [pool.submit(job) for job in jobs]
            for fut in as_completed(futures):
                try:
                    fut.result()
                except Exception as exc:  # noqa: BLE001 - never break the board on one optional feed
                    logger.warning('Betfair vendor optional event feed failed: %s', type(exc).__name__)

        return {
            **cls._merge_market_bundles(markets, odds_by_market, results_by_market),
            'warnings': warnings,
            'bookmaker': bookmaker,
            'fancy': fancy,
            'fancyResults': fancy_results,
        }

