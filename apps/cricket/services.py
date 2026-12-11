"""Business service & TTL caching layer for CricketData (CricAPI)."""
import logging
from typing import Any, Dict, List, Optional

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .client import CricketApiError, CricketDataClient
from .constants import (
    CACHE_KEY_CRIC_SCORE,
    CACHE_KEY_CURRENT_MATCHES,
    CACHE_KEY_MATCH_INFO_PREFIX,
    CRIC_SCORE_CACHE_TTL_SECONDS,
    DEFAULT_MATCH_LIMIT,
    MATCH_INFO_CACHE_TTL_SECONDS,
    MAX_MATCH_LIMIT,
    STALE_CACHE_TTL_SECONDS,
)
from .serializers import (
    normalize_cric_score,
    normalize_current_match,
    to_admin_sport_event,
    to_binary_market,
)

logger = logging.getLogger(__name__)

_STATE_PRIORITY = {'live': 0, 'upcoming': 1, 'finished': 2}


class CricketDataService:
    """Fetches, normalizes, and caches CricketData feeds to preserve API quota."""

    @staticmethod
    def _cache_ttl() -> int:
        return max(15, int(getattr(settings, 'CRICKET_DATA_CACHE_SECONDS', 120)))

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
            raw = CricketDataClient.fetch_endpoint(endpoint, params=params)
        except CricketApiError:
            stale = cache.get(stale_key)
            if stale is not None:
                return {**stale, 'fromCache': True, 'stale': True}
            raise

        info = raw.get('info') or {}
        snapshot = {
            'data': raw.get('data'),
            'info': {
                'hitsToday': info.get('hitsToday'),
                'hitsLimit': info.get('hitsLimit'),
                'totalRows': info.get('totalRows'),
            },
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
        """Return merged live, upcoming, and recent cricket matches + BinaryMarkets."""
        safe_limit = max(1, min(int(limit or DEFAULT_MATCH_LIMIT), MAX_MATCH_LIMIT))

        current_snapshot = cls._fetch_cached_payload(
            CACHE_KEY_CURRENT_MATCHES,
            'currentMatches',
            params={'offset': 0},
            force_refresh=force_refresh,
        )
        score_snapshot: Optional[Dict[str, Any]] = None
        try:
            score_snapshot = cls._fetch_cached_payload(
                CACHE_KEY_CRIC_SCORE,
                'cricScore',
                ttl=CRIC_SCORE_CACHE_TTL_SECONDS,
                force_refresh=force_refresh,
            )
        except CricketApiError:
            score_snapshot = None

        merged_by_id: Dict[str, Dict[str, Any]] = {}

        if score_snapshot and isinstance(score_snapshot.get('data'), list):
            for raw_item in score_snapshot['data']:
                if not isinstance(raw_item, dict):
                    continue
                norm = normalize_cric_score(raw_item)
                if norm['id']:
                    merged_by_id[norm['id']] = norm

        for raw_item in current_snapshot.get('data') or []:
            if not isinstance(raw_item, dict):
                continue
            norm = normalize_current_match(raw_item)
            if not norm['id']:
                continue
            prev = merged_by_id.get(norm['id'])
            if prev and not norm.get('series'):
                norm['series'] = prev.get('series', '')
            if prev:
                # Preserve team logos if currentMatches omitted any
                for idx, team in enumerate(norm.get('teams') or []):
                    if not team.get('logo') and idx < len(prev.get('teams') or []):
                        team['logo'] = prev['teams'][idx].get('logo', '')
            merged_by_id[norm['id']] = norm

        all_matches = sorted(
            merged_by_id.values(),
            key=lambda m: (
                _STATE_PRIORITY.get(m.get('matchState', 'upcoming'), 3),
                0 if m.get('scoreSummary') else 1,
                m.get('dateTimeGMT') or '',
            ),
        )

        counts = {
            'total': len(all_matches),
            'live': sum(1 for m in all_matches if m.get('matchState') == 'live'),
            'upcoming': sum(1 for m in all_matches if m.get('matchState') == 'upcoming'),
            'finished': sum(1 for m in all_matches if m.get('matchState') == 'finished'),
        }

        norm_filter = str(status_filter or 'all').strip().lower()
        if norm_filter in ('live', 'upcoming', 'finished'):
            filtered = [m for m in all_matches if m.get('matchState') == norm_filter]
        else:
            filtered = all_matches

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
            'fromCache': bool(current_snapshot.get('fromCache')),
            'fetchedAt': current_snapshot.get('fetchedAt'),
            'info': current_snapshot.get('info') or {},
        }

    @classmethod
    def get_scores_feed(cls, limit: int = DEFAULT_MATCH_LIMIT, force_refresh: bool = False) -> Dict[str, Any]:
        safe_limit = max(1, min(int(limit or DEFAULT_MATCH_LIMIT), MAX_MATCH_LIMIT))
        snapshot = cls._fetch_cached_payload(
            CACHE_KEY_CRIC_SCORE,
            'cricScore',
            force_refresh=force_refresh,
        )
        matches = [
            normalize_cric_score(item)
            for item in (snapshot.get('data') or [])
            if isinstance(item, dict)
        ]
        matches.sort(
            key=lambda m: (
                _STATE_PRIORITY.get(m.get('matchState', 'upcoming'), 3),
                m.get('dateTimeGMT') or '',
            )
        )
        sliced = matches[:safe_limit]
        return {
            'scores': sliced,
            'binaryMarkets': [
                to_binary_market(m)
                for m in sliced
                if m.get('matchState') in ('live', 'upcoming')
            ],
            'fromCache': bool(snapshot.get('fromCache')),
            'fetchedAt': snapshot.get('fetchedAt'),
            'info': snapshot.get('info') or {},
        }

    @classmethod
    def get_match_detail(cls, match_id: str, force_refresh: bool = False) -> Dict[str, Any]:
        clean_id = str(match_id or '').strip()
        if clean_id.startswith('cric-'):
            clean_id = clean_id[5:]
        snapshot = cls._fetch_cached_payload(
            f"{CACHE_KEY_MATCH_INFO_PREFIX}{clean_id}",
            'match_info',
            params={'id': clean_id},
            ttl=MATCH_INFO_CACHE_TTL_SECONDS,
            force_refresh=force_refresh,
        )
        raw = snapshot.get('data') or {}
        normalized = normalize_current_match(raw) if isinstance(raw, dict) else {}
        return {
            'match': normalized,
            'rawDetail': {
                'tossWinner': raw.get('tossWinner') if isinstance(raw, dict) else None,
                'tossChoice': raw.get('tossChoice') if isinstance(raw, dict) else None,
                'matchWinner': raw.get('matchWinner') if isinstance(raw, dict) else None,
                'score': raw.get('score') if isinstance(raw, dict) else [],
                'venue': raw.get('venue') if isinstance(raw, dict) else '',
            },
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
            'info': feed['info'],
        }

