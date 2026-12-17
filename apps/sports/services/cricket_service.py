"""
Cricket Database API Integration Service (https://cricketdatabase.com/).

Official REST API Base: https://api.cricketdatabase.com/v1
Authentication: `Authorization: Bearer <CRICKET_DATABASE_API_KEY>` (never `?key=` query param).
"""
from datetime import datetime, timezone as dt_timezone
import hashlib
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger('apps.sports')

SAFE_SLUG_RE = re.compile(r'^[A-Za-z0-9_-]{2,160}$')


class SportsProviderError(Exception):
    """Structured error raised by Cricket, Football, or Tennis data providers."""

    def __init__(
        self,
        message: str,
        code: str = 'PROVIDER_ERROR',
        status_code: int = 502,
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


CRICKET_CAPABILITIES = {
    'oddsSupported': False,
    'bookmakerFancySupported': False,
    'resultsSupported': True,
    'fancyResultsSupported': False,
    'liveScoreSupported': True,
    'scorecardSupported': True,
    'ballByBallScoreSupported': True,
    'statisticsSupported': True,
    'notice': (
        'Powered by Cricket Database API (results, scorecards, players, teams, and '
        'ball-by-ball coverage subject to your subscription window). Live /v1/live feed '
        'requires a paid plan; free plan supports 50 calls/day across the last 30 days. '
        'Cricket Database does not supply sportsbook betting odds.'
    ),
}


def _short_cache_key(prefix: str, suffix: str) -> str:
    if len(prefix) + len(suffix) <= 180:
        return f'{prefix}{suffix}'
    digest = hashlib.md5(suffix.encode('utf-8')).hexdigest()
    return f'{prefix}{digest}'


def _parse_int(val: Any) -> Optional[int]:
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _map_cricket_status(match_obj: Dict[str, Any], is_live_endpoint: bool = False) -> str:
    if is_live_endpoint:
        state = str(match_obj.get('state') or 'live').strip().lower()
        if state == 'live':
            return 'live'
        if state in ('upcoming', 'scheduled', 'pre_match'):
            return 'upcoming'
        return 'completed'

    if match_obj.get('result'):
        return 'completed'

    date_str = str(match_obj.get('date') or match_obj.get('starts_at') or '').strip()
    if date_str:
        today_str = datetime.now(dt_timezone.utc).strftime('%Y-%m-%d')
        if date_str[:10] > today_str:
            return 'upcoming'
        if date_str[:10] == today_str:
            return 'live'
    return 'completed'


class CricketDatabaseService:
    """Centralized backend service for Cricket Database API (`https://api.cricketdatabase.com/v1`)."""

    RATE_META_CACHE_KEY = 'cricketdb:rate_meta:v1'
    LIVE_UNSUPPORTED_CACHE_KEY = 'cricketdb:live_plan_restricted:v1'

    @staticmethod
    def get_config() -> Dict[str, Any]:
        return {
            'base_url': str(
                getattr(settings, 'CRICKET_DATABASE_API_BASE_URL', 'https://api.cricketdatabase.com/v1') or ''
            ).strip().rstrip('/'),
            'api_key': str(getattr(settings, 'CRICKET_DATABASE_API_KEY', '') or '').strip(),
            'timeout_seconds': max(3, int(getattr(settings, 'CRICKET_DATABASE_TIMEOUT_SECONDS', 10))),
            'cache_seconds': max(30, int(getattr(settings, 'CRICKET_DATABASE_CACHE_SECONDS', 180))),
        }

    @classmethod
    def is_configured(cls) -> bool:
        cfg = cls.get_config()
        return bool(cfg['base_url'] and cfg['api_key'])

    @classmethod
    def _record_rate_headers(cls, headers: Any) -> None:
        if not headers:
            return
        meta = {
            'limit': _parse_int(headers.get('X-RateLimit-Limit')),
            'remaining': _parse_int(headers.get('X-RateLimit-Remaining')),
            'reset': headers.get('X-RateLimit-Reset'),
            'updatedAt': datetime.now(dt_timezone.utc).isoformat(),
        }
        cache.set(cls.RATE_META_CACHE_KEY, meta, timeout=3600)

    @classmethod
    def get_cached_rate_meta(cls) -> Dict[str, Any]:
        return cache.get(cls.RATE_META_CACHE_KEY) or {}

    @classmethod
    def _request_raw(
        cls,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        require_auth: bool = True,
        cache_ttl: Optional[int] = None,
        refresh: bool = False,
    ) -> Dict[str, Any]:
        cfg = cls.get_config()
        if not cfg['base_url']:
            raise SportsProviderError(
                'Cricket Database base URL is not configured.',
                code='PROVIDER_UNCONFIGURED',
                status_code=503,
            )
        if require_auth and not cfg['api_key']:
            raise SportsProviderError(
                'CRICKET_DATABASE_API_KEY is not configured in backend environment variables.',
                code='MISSING_CREDENTIALS',
                status_code=503,
            )

        clean_path = '/' + str(path or '').lstrip('/')
        clean_params = {k: str(v) for k, v in (params or {}).items() if v not in (None, '')}
        query_str = urlencode(clean_params) if clean_params else ''
        url = f"{cfg['base_url']}{clean_path}{f'?{query_str}' if query_str else ''}"

        cache_key = _short_cache_key('cricketdb:resp:v1:', f'{clean_path}?{query_str}')
        ttl = cfg['cache_seconds'] if cache_ttl is None else cache_ttl
        if not refresh and ttl > 0:
            cached = cache.get(cache_key)
            if cached is not None:
                return cached

        headers = {
            'Accept': 'application/json',
            'User-Agent': 'Aura365-Gaming-Backend/1.0',
        }
        if require_auth and cfg['api_key']:
            headers['Authorization'] = f"Bearer {cfg['api_key']}"

        last_exc: Optional[Exception] = None
        for attempt in range(2):
            req = Request(url, headers=headers, method='GET')
            try:
                with urlopen(req, timeout=cfg['timeout_seconds']) as resp:
                    cls._record_rate_headers(getattr(resp, 'headers', None))
                    body_text = resp.read().decode('utf-8')
                    payload = json.loads(body_text)
                    if not isinstance(payload, dict):
                        raise SportsProviderError(
                            'Unexpected response payload from Cricket Database API.',
                            code='UPSTREAM_ERROR',
                            status_code=502,
                        )
                    if ttl > 0:
                        cache.set(cache_key, payload, timeout=ttl)
                    return payload
            except HTTPError as exc:
                cls._record_rate_headers(getattr(exc, 'headers', None))
                err_body = ''
                try:
                    err_body = exc.read().decode('utf-8', 'ignore')
                except Exception:
                    pass
                err_json = {}
                try:
                    parsed_err = json.loads(err_body)
                    if isinstance(parsed_err, dict):
                        err_json = parsed_err
                except Exception:
                    pass
                detail_msg = str(
                    err_json.get('error')
                    or err_json.get('message')
                    or ''
                ).strip()

                logger.warning('CricketDatabase API HTTP error path=%s status=%s', clean_path, exc.code)
                if exc.code == 401:
                    raise SportsProviderError(
                        'Invalid or expired Cricket Database API key (HTTP 401).',
                        code='INVALID_API_KEY',
                        status_code=401,
                    ) from exc
                if exc.code in (402, 403):
                    raise SportsProviderError(
                        detail_msg or 'This Cricket Database endpoint is restricted under your current plan (HTTP 403).',
                        code='PLAN_RESTRICTED',
                        status_code=403,
                    ) from exc
                if exc.code == 404:
                    raise SportsProviderError(
                        f'Cricket record not found for {clean_path}.',
                        code='NOT_FOUND',
                        status_code=404,
                    ) from exc
                if exc.code == 429:
                    raise SportsProviderError(
                        'Cricket Database daily/minute rate limit reached. Try again after reset.',
                        code='RATE_LIMITED',
                        status_code=429,
                    ) from exc
                if exc.code in (500, 502, 503, 504) and attempt == 0:
                    last_exc = exc
                    time.sleep(0.35)
                    continue
                raise SportsProviderError(
                    detail_msg or f'Cricket Database API error (HTTP {exc.code}).',
                    code='UPSTREAM_ERROR',
                    status_code=502,
                ) from exc
            except (URLError, TimeoutError, OSError) as exc:
                last_exc = exc
                logger.warning('CricketDatabase API network error path=%s err=%s', clean_path, type(exc).__name__)
                if attempt == 0:
                    time.sleep(0.35)
                    continue
                raise SportsProviderError(
                    'Unable to reach Cricket Database API (network or timeout).',
                    code='NETWORK_ERROR',
                    status_code=503,
                ) from exc
            except ValueError as exc:
                raise SportsProviderError(
                    'Malformed JSON received from Cricket Database API.',
                    code='UPSTREAM_ERROR',
                    status_code=502,
                ) from exc

        raise SportsProviderError(
            f'Cricket Database API request failed: {last_exc}',
            code='NETWORK_ERROR',
            status_code=503,
        )

    @classmethod
    def get_status(cls, refresh: bool = False) -> Dict[str, Any]:
        payload = cls._request_raw('/status', require_auth=False, cache_ttl=120, refresh=refresh)
        return payload.get('data') or {}

    @classmethod
    def get_usage(cls) -> Dict[str, Any]:
        payload = cls._request_raw('/usage', require_auth=True, cache_ttl=30)
        return {'usage': payload.get('data') or {}, 'meta': payload.get('meta') or {}}

    @classmethod
    def _normalize_match_item(cls, raw: Dict[str, Any], *, is_live_endpoint: bool = False) -> Optional[Dict[str, Any]]:
        slug = str(raw.get('match') or '').strip()
        if not slug:
            return None

        teams_raw = raw.get('teams') if isinstance(raw.get('teams'), list) else []
        t1 = teams_raw[0] if len(teams_raw) > 0 and isinstance(teams_raw[0], dict) else {}
        t2 = teams_raw[1] if len(teams_raw) > 1 and isinstance(teams_raw[1], dict) else {}

        home_team = str(t1.get('name') or 'Team 1').strip()
        away_team = str(t2.get('name') or 'Team 2').strip()
        display_name = str(raw.get('name') or f'{home_team} v {away_team}').strip()

        comp_raw = raw.get('competition')
        if isinstance(comp_raw, dict):
            comp_id = str(comp_raw.get('competition') or comp_raw.get('slug') or '').strip()
            comp_name = str(comp_raw.get('name') or '').strip()
        else:
            comp_name = str(raw.get('competition_name') or comp_raw or '').strip()
            comp_id = re.sub(r'[^a-z0-9]+', '-', comp_name.lower()).strip('-')

        raw_format = str(raw.get('format') or '').strip()
        raw_gender = str(raw.get('gender') or '').strip()
        fmt_upper = raw_format.upper() if raw_format else 'CRICKET'
        tier = 'international' if raw_format.lower() in ('test', 'odi', 't20i', 'odm') or raw.get('international') else 'domestic'

        score_parts = []
        for t in (t1, t2):
            if t.get('name') and t.get('score'):
                overs_txt = f" ({t['overs']} ov)" if t.get('overs') and '(' not in str(t['score']) else ''
                score_parts.append(f"{t['name']}: {t['score']}{overs_txt}")

        return {
            'eventId': slug,
            'name': display_name,
            'homeTeam': home_team,
            'awayTeam': away_team,
            'homeScore': t1.get('score'),
            'awayScore': t2.get('score'),
            'scoreSummary': ' | '.join(score_parts) if score_parts else (str(raw.get('status') or '') or None),
            'result': raw.get('result'),
            'format': fmt_upper,
            'gender': raw_gender,
            'coverage': str(raw.get('coverage') or ('full' if is_live_endpoint else 'summary')),
            'stage': raw.get('stage'),
            'venue': raw.get('venue'),
            'openDate': raw.get('starts_at') or raw.get('date'),
            'marketCount': 0,
            'competitionId': comp_id,
            'competitionName': comp_name or fmt_upper,
            'sport': 'cricket',
            'tier': tier,
            'status': _map_cricket_status(raw, is_live_endpoint=is_live_endpoint),
            'depth': raw.get('depth') if isinstance(raw.get('depth'), dict) else {},
            'innings': raw.get('innings') if isinstance(raw.get('innings'), list) else [],
        }

    @classmethod
    def get_competitions(cls, *, limit: int = 50, refresh: bool = False) -> List[Dict[str, Any]]:
        payload = cls._request_raw('/competitions', params={'limit': str(limit)}, cache_ttl=600, refresh=refresh)
        rows = payload.get('data') if isinstance(payload.get('data'), list) else []
        competitions = []
        for row in rows:
            if not isinstance(row, dict) or not row.get('competition'):
                continue
            competitions.append({
                'competitionId': str(row['competition']),
                'name': str(row.get('name') or row['competition']),
                'region': str(row.get('country') or row.get('kind') or ''),
                'kind': str(row.get('kind') or ''),
                'gender': str(row.get('gender') or ''),
                'matchesCount': int(row.get('matches') or 0),
                'marketCount': int(row.get('matches') or 0),
            })
        return competitions

    @classmethod
    def search_entities(cls, query: str, refresh: bool = False) -> Dict[str, Any]:
        q = str(query or '').strip()[:80]
        if len(q) < 2:
            raise SportsProviderError('Provide at least 2 characters for Cricket search.', code='INVALID_PARAM', status_code=400)
        payload = cls._request_raw('/search', params={'q': q}, cache_ttl=300, refresh=refresh)
        return payload.get('data') or {}

    @classmethod
    def get_player_stats(cls, player_slug: str, refresh: bool = False) -> Dict[str, Any]:
        clean = str(player_slug or '').strip()
        if not SAFE_SLUG_RE.match(clean):
            raise SportsProviderError('Invalid player identifier.', code='INVALID_PARAM', status_code=400)
        profile = cls._request_raw(f'/players/{quote(clean, safe="")}', cache_ttl=600, refresh=refresh)
        stats = cls._request_raw(f'/players/{quote(clean, safe="")}/stats', cache_ttl=600, refresh=refresh)
        return {'profile': profile.get('data') or {}, 'stats': stats.get('data') or {}}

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
        from .streaming_service import VideoStreamingService

        notices: List[str] = []
        plan_meta: Dict[str, Any] = {}
        matches_by_slug: Dict[str, Dict[str, Any]] = {}
        live_supported = False

        if not cache.get(cls.LIVE_UNSUPPORTED_CACHE_KEY):
            try:
                live_resp = cls._request_raw('/live', cache_ttl=30, refresh=refresh)
                plan_meta = live_resp.get('meta') or {}
                live_data = live_resp.get('data') or {}
                live_rows = live_data.get('results') if isinstance(live_data.get('results'), list) else (
                    live_data if isinstance(live_data, list) else []
                )
                live_supported = True
                for item in live_rows:
                    norm = cls._normalize_match_item(item, is_live_endpoint=True)
                    if norm:
                        matches_by_slug[norm['eventId']] = norm
            except SportsProviderError as exc:
                if exc.code == 'PLAN_RESTRICTED':
                    cache.set(cls.LIVE_UNSUPPORTED_CACHE_KEY, True, timeout=1800)
                    notices.append(
                        'Live /v1/live score endpoint requires a paid Cricket Database plan; '
                        'showing recent matches and scorecards available under your current key.'
                    )
                elif exc.code in ('MISSING_CREDENTIALS', 'INVALID_API_KEY', 'RATE_LIMITED'):
                    raise
                else:
                    notices.append(exc.message)

        params: Dict[str, Any] = {'limit': '40'}
        if competition_id:
            params['competition'] = competition_id
        matches_resp = cls._request_raw('/matches', params=params, cache_ttl=180, refresh=refresh)
        if not plan_meta:
            plan_meta = matches_resp.get('meta') or {}
        rows = matches_resp.get('data') if isinstance(matches_resp.get('data'), list) else []
        for item in rows:
            norm = cls._normalize_match_item(item, is_live_endpoint=False)
            if norm and norm['eventId'] not in matches_by_slug:
                matches_by_slug[norm['eventId']] = norm

        if len(matches_by_slug) < 10 and not competition_id:
            try:
                yest_resp = cls._request_raw('/results/yesterday', cache_ttl=300, refresh=refresh)
                yest_data = yest_resp.get('data') or {}
                yest_rows = yest_data.get('results') if isinstance(yest_data.get('results'), list) else []
                for item in yest_rows:
                    norm = cls._normalize_match_item(item, is_live_endpoint=False)
                    if norm and norm['eventId'] not in matches_by_slug:
                        matches_by_slug[norm['eventId']] = norm
            except SportsProviderError as exc:
                notices.append(exc.message)

        all_matches = list(matches_by_slug.values())
        comp_map: Dict[str, Dict[str, Any]] = {}
        for m in all_matches:
            cid = m.get('competitionId') or ''
            cname = m.get('competitionName') or ''
            if cid and cname and cid not in comp_map:
                comp_map[cid] = {
                    'competitionId': cid,
                    'name': cname,
                    'region': m.get('format') or '',
                    'marketCount': 1,
                    'tier': m.get('tier', 'domestic'),
                }
            elif cid in comp_map:
                comp_map[cid]['marketCount'] += 1

        filtered = all_matches
        if competition_id:
            filtered = [m for m in filtered if m.get('competitionId') == competition_id]
        if tournament:
            t_low = tournament.lower()
            filtered = [m for m in filtered if t_low in (m.get('competitionName') or '').lower()]
        norm_status = str(status_filter or 'all').lower()
        if norm_status in ('live', 'upcoming', 'completed'):
            filtered = [m for m in filtered if m.get('status') == norm_status]
        norm_tier = str(tier_filter or 'all').lower()
        if norm_tier in ('international', 'domestic'):
            filtered = [m for m in filtered if m.get('tier') == norm_tier]

        live_up = sorted(
            [m for m in filtered if m.get('status') in ('live', 'upcoming')],
            key=lambda m: str(m.get('openDate') or ''),
        )
        comp_list = sorted(
            [m for m in filtered if m.get('status') == 'completed'],
            key=lambda m: str(m.get('openDate') or ''),
            reverse=True,
        )
        ordered = live_up + comp_list

        return {
            'sport': 'cricket',
            'sportId': 'cricket-database',
            'providerName': 'Cricket Database',
            'providerAvailable': True,
            'plan': str(plan_meta.get('plan') or 'free'),
            'rateLimit': cls.get_cached_rate_meta(),
            'competitions': list(comp_map.values()),
            'matches': ordered[:50],
            'capabilities': {
                **CRICKET_CAPABILITIES,
                'liveFeedPlanActive': live_supported,
                'videoStreamSupported': VideoStreamingService.is_streaming_enabled(),
            },
            'notice': ' '.join(notices) if notices else CRICKET_CAPABILITIES['notice'],
        }

    @classmethod
    def get_match_detail(cls, event_id: str, *, refresh: bool = False, include_deliveries: bool = True) -> Dict[str, Any]:
        from .streaming_service import VideoStreamingService

        clean_slug = str(event_id or '').strip()
        if not SAFE_SLUG_RE.match(clean_slug):
            raise SportsProviderError('Invalid Cricket match identifier.', code='INVALID_EVENT_ID', status_code=400)

        warnings: List[str] = []
        match_resp = cls._request_raw(f'/matches/{quote(clean_slug, safe="")}', cache_ttl=180, refresh=refresh)
        match_data = match_resp.get('data') or {}
        plan_meta = match_resp.get('meta') or {}

        scorecard_data: Optional[Dict[str, Any]] = None
        try:
            sc_resp = cls._request_raw(f'/matches/{quote(clean_slug, safe="")}/scorecard', cache_ttl=180, refresh=refresh)
            scorecard_data = sc_resp.get('data') or {}
        except SportsProviderError as exc:
            warnings.append(f'Scorecard: {exc.message}')

        deliveries_data: Optional[Dict[str, Any]] = None
        deliveries_meta: Dict[str, Any] = {}
        if include_deliveries:
            try:
                deliv_resp = cls._request_raw(f'/matches/{quote(clean_slug, safe="")}/deliveries', cache_ttl=180, refresh=refresh)
                deliveries_data = deliv_resp.get('data') or {}
                deliveries_meta = deliv_resp.get('meta') or {}
                if deliveries_meta.get('held_back'):
                    warnings.append(
                        f"Free-plan sample: showing initial deliveries only "
                        f"({deliveries_meta['held_back']} deliveries restricted to paid plans)."
                    )
            except SportsProviderError as exc:
                warnings.append(f'Ball-by-ball deliveries: {exc.message}')

        teams_raw = match_data.get('teams') if isinstance(match_data.get('teams'), list) else []
        t1 = teams_raw[0].get('name') if len(teams_raw) > 0 and isinstance(teams_raw[0], dict) else 'Team 1'
        t2 = teams_raw[1].get('name') if len(teams_raw) > 1 and isinstance(teams_raw[1], dict) else 'Team 2'
        comp_obj = match_data.get('competition') if isinstance(match_data.get('competition'), dict) else {}

        return {
            'sport': 'cricket',
            'providerName': 'Cricket Database',
            'eventId': clean_slug,
            'eventName': f'{t1} v {t2}',
            'competitionName': comp_obj.get('name') or str(match_data.get('format') or '').upper(),
            'openDate': match_data.get('date'),
            'status': _map_cricket_status(match_data),
            'format': str(match_data.get('format') or '').upper(),
            'gender': match_data.get('gender'),
            'coverage': match_data.get('coverage'),
            'result': match_data.get('result'),
            'toss': match_data.get('toss'),
            'venue': match_data.get('venue'),
            'officials': match_data.get('officials'),
            'playerOfTheMatch': match_data.get('player_of_the_match') or [],
            'teams': teams_raw,
            'innings': match_data.get('innings') or [],
            'scorecard': scorecard_data,
            'deliveries': deliveries_data,
            'deliveriesMeta': deliveries_meta,
            'plan': str(plan_meta.get('plan') or 'free'),
            'rateLimit': cls.get_cached_rate_meta(),
            'markets': [],
            'results': [],
            'capabilities': {
                **CRICKET_CAPABILITIES,
                'videoStreamSupported': VideoStreamingService.is_streaming_enabled(),
            },
            'warnings': warnings,
        }

    @classmethod
    def get_match_result_for_settlement(cls, event_id: str) -> Optional[Dict[str, Any]]:
        if not cls.is_configured() or not SAFE_SLUG_RE.match(str(event_id or '').strip()):
            return None
        try:
            resp = cls._request_raw(f'/matches/{quote(str(event_id).strip(), safe="")}', cache_ttl=120)
        except SportsProviderError:
            return None

        data = resp.get('data') or {}
        res_text = str(data.get('result') or '').strip()
        if not res_text:
            return None

        low = res_text.lower()
        if 'no result' in low or 'abandoned' in low or 'cancelled' in low:
            return {'completed': True, 'winnerName': '', 'isVoid': True, 'resultText': res_text}

        winner_name = ''
        for t in (data.get('teams') or []):
            if isinstance(t, dict) and t.get('won') is True and t.get('name'):
                winner_name = str(t['name']).strip()
                break
        if not winner_name and ' won ' in low:
            winner_name = res_text.split(' won ', 1)[0].strip()

        return {'completed': True, 'winnerName': winner_name, 'isVoid': False, 'resultText': res_text}
