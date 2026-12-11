"""Business service & TTL caching layer for Live Tennis API."""
from typing import Any, Dict, List, Optional

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .client import TennisApiError, TennisDataClient
from .constants import (
    CACHE_KEY_MATCH_DETAIL_PREFIX,
    CACHE_KEY_MATCHES,
    DEFAULT_MATCH_LIMIT,
    MATCH_DETAIL_CACHE_TTL_SECONDS,
    MAX_MATCH_LIMIT,
    STALE_CACHE_TTL_SECONDS,
)
from .serializers import normalize_tennis_match, to_admin_sport_event, to_binary_market

_STATE_PRIORITY = {'live': 0, 'upcoming': 1, 'finished': 2}


class TennisDataService:
    """Fetches, normalizes, and caches Live Tennis API matches."""

    @staticmethod
    def _cache_ttl() -> int:
        return max(15, int(getattr(settings, 'TENNIS_DATA_CACHE_SECONDS', 30)))

    @classmethod
    def _fetch_cached_payload(
        cls,
        cache_key: str,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        ttl: Optional[int] = None,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        stale_key = f"{cache_key}:stale"
        if not force_refresh:
            cached = cache.get(cache_key)
            if cached is not None:
                return {**cached, 'fromCache': True}

        try:
            raw = TennisDataClient.fetch_endpoint(endpoint, params=params)
        except TennisApiError:
            stale = cache.get(stale_key)
            if stale is not None:
                return {**stale, 'fromCache': True, 'stale': True}
            raise

        snapshot = {
            'data': raw.get('data'),
            'meta': raw.get('meta') or {},
            'fetchedAt': timezone.now().isoformat(),
        }
        cache_ttl = ttl if ttl is not None else cls._cache_ttl()
        cache.set(cache_key, snapshot, timeout=cache_ttl)
        cache.set(stale_key, snapshot, timeout=STALE_CACHE_TTL_SECONDS)
        return {**snapshot, 'fromCache': False}

    @classmethod
    def get_matches_feed(
        cls,
        status_filter: str = 'all',
        limit: int = DEFAULT_MATCH_LIMIT,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        safe_limit = max(1, min(int(limit or DEFAULT_MATCH_LIMIT), MAX_MATCH_LIMIT))
        snapshot = cls._fetch_cached_payload(
            CACHE_KEY_MATCHES,
            'matches',
            params={'limit': MAX_MATCH_LIMIT},
            force_refresh=force_refresh,
        )

        normalized: List[Dict[str, Any]] = []
        for raw_item in snapshot.get('data') or []:
            if not isinstance(raw_item, dict):
                continue
            item = normalize_tennis_match(raw_item)
            if item['id']:
                normalized.append(item)

        normalized.sort(
            key=lambda m: (
                _STATE_PRIORITY.get(m.get('matchState', 'upcoming'), 3),
                0 if m.get('scoreSummary') else 1,
                m.get('dateTimeGMT') or '',
            )
        )

        counts = {
            'total': len(normalized),
            'live': sum(1 for m in normalized if m.get('matchState') == 'live'),
            'upcoming': sum(1 for m in normalized if m.get('matchState') == 'upcoming'),
            'finished': sum(1 for m in normalized if m.get('matchState') == 'finished'),
        }

        norm_filter = str(status_filter or 'all').strip().lower()
        if norm_filter in ('live', 'upcoming', 'finished'):
            filtered = [m for m in normalized if m.get('matchState') == norm_filter]
        else:
            filtered = normalized

        sliced = filtered[:safe_limit]
        binary_markets = [
            to_binary_market(m)
            for m in sliced
            if m.get('matchState') in ('live', 'upcoming')
        ][:safe_limit]

        return {
            'matches': sliced,
            'binaryMarkets': binary_markets,
            'counts': counts,
            'fromCache': bool(snapshot.get('fromCache')),
            'fetchedAt': snapshot.get('fetchedAt'),
        }

    @classmethod
    def get_match_detail(cls, match_id: str, force_refresh: bool = False) -> Dict[str, Any]:
        clean_id = str(match_id or '').strip()
        if clean_id.startswith('ten-'):
            clean_id = clean_id[4:]
        snapshot = cls._fetch_cached_payload(
            f"{CACHE_KEY_MATCH_DETAIL_PREFIX}{clean_id}",
            f"matches/{clean_id}",
            ttl=MATCH_DETAIL_CACHE_TTL_SECONDS,
            force_refresh=force_refresh,
        )
        raw = snapshot.get('data')
        if isinstance(raw, dict) and 'id' not in raw and isinstance(raw.get('match'), dict):
            raw = raw.get('match')
        return {
            'match': normalize_tennis_match(raw) if isinstance(raw, dict) and raw else None,
            'fromCache': bool(snapshot.get('fromCache')),
            'fetchedAt': snapshot.get('fetchedAt'),
        }

    @classmethod
    def get_admin_events(
        cls,
        status_filter: str = 'all',
        limit: int = DEFAULT_MATCH_LIMIT,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        feed = cls.get_matches_feed(
            status_filter=status_filter,
            limit=limit,
            force_refresh=force_refresh,
        )
        return {
            'events': [to_admin_sport_event(m) for m in feed['matches']],
            'matches': feed['matches'],
            'counts': feed['counts'],
            'fromCache': feed['fromCache'],
            'fetchedAt': feed['fetchedAt'],
        }

