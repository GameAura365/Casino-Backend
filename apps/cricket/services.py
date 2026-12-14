"""Business service & TTL caching layer for Sportradar Cricket v2."""
import logging
from typing import Any, Dict, List, Optional

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .client import CricketApiError, CricketDataClient
from .constants import (
    CACHE_KEY_DAILY_RESULTS_PREFIX,
    CACHE_KEY_DAILY_SCHEDULE_PREFIX,
    CACHE_KEY_LIVE_SCHEDULE,
    CACHE_KEY_MATCH_SUMMARY_PREFIX,
    CACHE_KEY_MATCH_TIMELINE_PREFIX,
    DEFAULT_MATCH_LIMIT,
    LIVE_SUMMARY_ENRICH_CAP,
    MATCH_SUMMARY_CACHE_TTL_SECONDS,
    MATCH_TIMELINE_CACHE_TTL_SECONDS,
    MAX_MATCH_LIMIT,
    STALE_CACHE_TTL_SECONDS,
)
from .serializers import (
    normalize_sportradar_event,
    normalize_sportradar_timeline,
    to_admin_sport_event,
    to_binary_market,
)

logger = logging.getLogger(__name__)

_STATE_PRIORITY = {'live': 0, 'upcoming': 1, 'finished': 2}


class CricketDataService:
    """Fetches, normalizes, and caches Sportradar Cricket feeds to preserve quota."""

    @staticmethod
    def _cache_ttl() -> int:
        return max(15, int(getattr(settings, 'CRICKET_DATA_CACHE_SECONDS', 45)))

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

        snapshot = {
            'data': raw,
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
        """Return merged live, upcoming, and recent Sportradar cricket matches + BinaryMarkets."""
        safe_limit = max(1, min(int(limit or DEFAULT_MATCH_LIMIT), MAX_MATCH_LIMIT))
        today_str = timezone.now().strftime('%Y-%m-%d')

        live_snapshot = cls._fetch_cached_payload(
            CACHE_KEY_LIVE_SCHEDULE,
            'schedules/live/schedule.json',
            force_refresh=force_refresh,
        )

        daily_events: List[Dict[str, Any]] = []
        try:
            daily_snapshot = cls._fetch_cached_payload(
                f"{CACHE_KEY_DAILY_SCHEDULE_PREFIX}{today_str}",
                f"schedules/{today_str}/schedule.json",
                force_refresh=force_refresh,
            )
            daily_events = (daily_snapshot.get('data') or {}).get('sport_events') or []
        except CricketApiError:
            daily_events = []

        results_by_id: Dict[str, Dict[str, Any]] = {}
        try:
            res_snapshot = cls._fetch_cached_payload(
                f"{CACHE_KEY_DAILY_RESULTS_PREFIX}{today_str}",
                f"schedules/{today_str}/results.json",
                ttl=120,
                force_refresh=force_refresh,
            )
            for res_item in (res_snapshot.get('data') or {}).get('results') or []:
                if not isinstance(res_item, dict):
                    continue
                ev_obj = res_item.get('sport_event') or {}
                eid = str(ev_obj.get('id') or '').strip()
                if eid:
                    results_by_id[eid] = res_item
        except CricketApiError:
            results_by_id = {}

        merged_events: Dict[str, Dict[str, Any]] = {}
        for ev in daily_events + ((live_snapshot.get('data') or {}).get('sport_events') or []):
            if not isinstance(ev, dict):
                continue
            eid = str(ev.get('id') or '').strip()
            if eid:
                merged_events[eid] = ev

        # Enrich live matches with live scores from matches/{id}/summary.json
        enriched_statuses: Dict[str, Dict[str, Any]] = {}
        live_ids = [
            eid
            for eid, ev in merged_events.items()
            if str(ev.get('status') or '').lower() in ('live', 'in_progress')
        ][:LIVE_SUMMARY_ENRICH_CAP]
        for eid in live_ids:
            try:
                summary_snap = cls._fetch_cached_payload(
                    f"{CACHE_KEY_MATCH_SUMMARY_PREFIX}{eid}",
                    f"matches/{eid}/summary.json",
                    ttl=MATCH_SUMMARY_CACHE_TTL_SECONDS,
                    force_refresh=force_refresh,
                )
                s_data = summary_snap.get('data') or {}
                if isinstance(s_data, dict):
                    if isinstance(s_data.get('sport_event'), dict):
                        merged_events[eid] = s_data['sport_event']
                    if isinstance(s_data.get('sport_event_status'), dict):
                        enriched_statuses[eid] = s_data['sport_event_status']
            except CricketApiError:
                continue

        normalized_list: List[Dict[str, Any]] = []
        for eid, ev in merged_events.items():
            status_obj = enriched_statuses.get(eid)
            if status_obj is None and eid in results_by_id:
                status_obj = results_by_id[eid].get('sport_event_status')
                if isinstance(results_by_id[eid].get('sport_event'), dict):
                    ev = results_by_id[eid]['sport_event']
            normalized_list.append(normalize_sportradar_event(ev, status_obj=status_obj))

        all_matches = sorted(
            normalized_list,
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
            'fromCache': bool(live_snapshot.get('fromCache')),
            'fetchedAt': live_snapshot.get('fetchedAt'),
            'info': {},
        }

    @classmethod
    def get_scores_feed(cls, limit: int = DEFAULT_MATCH_LIMIT, force_refresh: bool = False) -> Dict[str, Any]:
        feed = cls.get_matches_feed(status_filter='all', limit=limit, force_refresh=force_refresh)
        return {
            'scores': feed['matches'],
            'binaryMarkets': feed['binaryMarkets'],
            'fromCache': feed['fromCache'],
            'fetchedAt': feed['fetchedAt'],
            'info': feed['info'],
        }

    @classmethod
    def get_match_detail(cls, match_id: str, force_refresh: bool = False) -> Dict[str, Any]:
        clean_id = str(match_id or '').strip()
        if clean_id.startswith('cric-'):
            clean_id = clean_id[5:]

        summary_snap = cls._fetch_cached_payload(
            f"{CACHE_KEY_MATCH_SUMMARY_PREFIX}{clean_id}",
            f"matches/{clean_id}/summary.json",
            ttl=MATCH_SUMMARY_CACHE_TTL_SECONDS,
            force_refresh=force_refresh,
        )
        summary_data = summary_snap.get('data') or {}
        event_obj = summary_data.get('sport_event') or {}
        status_obj = summary_data.get('sport_event_status') or {}
        normalized = normalize_sportradar_event(event_obj, status_obj=status_obj) if isinstance(event_obj, dict) else {}

        timeline_raw: List[Dict[str, Any]] = []
        try:
            timeline_snap = cls._fetch_cached_payload(
                f"{CACHE_KEY_MATCH_TIMELINE_PREFIX}{clean_id}",
                f"matches/{clean_id}/timeline.json",
                ttl=MATCH_TIMELINE_CACHE_TTL_SECONDS,
                force_refresh=force_refresh,
            )
            t_data = timeline_snap.get('data') or {}
            timeline_raw = t_data.get('timeline') or []
            if not status_obj and isinstance(t_data.get('sport_event_status'), dict):
                status_obj = t_data['sport_event_status']
        except CricketApiError:
            timeline_raw = []

        timeline_info = normalize_sportradar_timeline(timeline_raw, status_obj=status_obj)

        toss_winner_name = None
        toss_winner_id = status_obj.get('toss_won_by') if isinstance(status_obj, dict) else None
        winner_id = status_obj.get('winner_id') if isinstance(status_obj, dict) else None
        winner_name = None
        for comp in (event_obj.get('competitors') or []):
            if not isinstance(comp, dict):
                continue
            if toss_winner_id and comp.get('id') == toss_winner_id:
                toss_winner_name = comp.get('name')
            if winner_id and comp.get('id') == winner_id:
                winner_name = comp.get('name')

        return {
            'match': normalized,
            'rawDetail': {
                'tossWinner': toss_winner_name or toss_winner_id,
                'tossChoice': status_obj.get('toss_decision') if isinstance(status_obj, dict) else None,
                'matchWinner': winner_name or winner_id,
                'score': normalized.get('scores') or [],
                'venue': normalized.get('venue') or '',
                'runRate': status_obj.get('run_rate') if isinstance(status_obj, dict) else None,
                'requiredRunRate': status_obj.get('required_run_rate') if isinstance(status_obj, dict) else None,
            },
            'timeline': timeline_info['timeline'],
            'nextBallMarket': timeline_info['nextBallMarket'],
            'fromCache': bool(summary_snap.get('fromCache')),
            'fetchedAt': summary_snap.get('fetchedAt'),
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
