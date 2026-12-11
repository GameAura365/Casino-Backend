"""Serializers and mappers for Live Tennis API -> User/Admin payloads."""
import hashlib
import re
from typing import Any, Dict, List

from .constants import DEFAULT_ODDS_PAIR_POOL


def _slug_id(value: str) -> str:
    return re.sub(r'[^a-z0-9_-]+', '-', str(value or '').lower()).strip('-') or 'tennis-tour'


def _format_set_scores(games: Any, points: Any, sets: Any, match_state: str) -> str:
    parts: List[str] = []
    if isinstance(games, list):
        for pair in games:
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                parts.append(f"{pair[0]}-{pair[1]}")
    score_str = ', '.join(parts)
    if match_state == 'live' and isinstance(points, (list, tuple)) and len(points) >= 2:
        pts = f"{points[0]}-{points[1]}"
        score_str = f"{score_str} [{pts}]" if score_str else f"[{pts}]"
    elif not score_str and isinstance(sets, (list, tuple)) and len(sets) >= 2:
        score_str = f"Sets {sets[0]}-{sets[1]}"
    return score_str


def normalize_tennis_match(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a match entry from Live Tennis API /v1/matches."""
    match_id = str(raw.get('id') or '').strip()
    players_raw = raw.get('players') or {}
    p1 = players_raw.get('p1') or {}
    p2 = players_raw.get('p2') or {}

    p1_name = str(p1.get('name') or 'Player 1')
    p2_name = str(p2.get('name') or 'Player 2')

    raw_status = str(raw.get('status') or '').strip().lower()
    if raw_status in ('live', 'in_progress', 'inplay', 'playing'):
        match_state = 'live'
    elif raw_status in ('completed', 'finished', 'ended', 'retired', 'walkover'):
        match_state = 'finished'
    else:
        match_state = 'upcoming'

    score_obj = raw.get('score') or {}
    sets = score_obj.get('sets') if isinstance(score_obj, dict) else None
    games = score_obj.get('games') if isinstance(score_obj, dict) else None
    points = score_obj.get('points') if isinstance(score_obj, dict) else None
    server = score_obj.get('server') if isinstance(score_obj, dict) else None

    score_summary = _format_set_scores(games, points, sets, match_state)
    sets_p1 = sets[0] if isinstance(sets, (list, tuple)) and len(sets) >= 2 else 0
    sets_p2 = sets[1] if isinstance(sets, (list, tuple)) and len(sets) >= 2 else 0

    tournament = str(raw.get('tournament') or 'Tennis Tour')
    tour = str(raw.get('tour') or '').upper()
    surface = str(raw.get('surface') or '').title()
    round_label = str(raw.get('round') or '')

    status_label = (
        f"LIVE · {score_summary}" if (match_state == 'live' and score_summary)
        else ('LIVE' if match_state == 'live' else (raw.get('outcome') or raw_status.title() or 'Scheduled'))
    )

    p1_games = ', '.join(str(g[0]) for g in (games or []) if isinstance(g, (list, tuple)) and len(g) >= 2)
    p2_games = ', '.join(str(g[1]) for g in (games or []) if isinstance(g, (list, tuple)) and len(g) >= 2)

    return {
        'id': match_id,
        'name': f"{p1_name} vs {p2_name}",
        'tournament': tournament,
        'tournamentId': str(raw.get('tournament_id') or _slug_id(tournament)),
        'tour': tour or 'ATP/WTA',
        'surface': surface,
        'round': round_label,
        'court': str(raw.get('court') or ''),
        'format': str(raw.get('format') or 'BO3'),
        'dateTimeGMT': str(raw.get('live_at') or raw.get('scheduled_time') or ''),
        'status': str(status_label),
        'matchState': match_state,
        'inPlay': match_state == 'live',
        'players': [
            {
                'id': p1.get('id'),
                'name': p1_name,
                'country': str(p1.get('country') or ''),
                'ranking': p1.get('ranking'),
                'sets': sets_p1,
                'gamesDisplay': p1_games,
                'point': points[0] if isinstance(points, (list, tuple)) and len(points) >= 2 else '',
                'serving': server == 1,
            },
            {
                'id': p2.get('id'),
                'name': p2_name,
                'country': str(p2.get('country') or ''),
                'ranking': p2.get('ranking'),
                'sets': sets_p2,
                'gamesDisplay': p2_games,
                'point': points[1] if isinstance(points, (list, tuple)) and len(points) >= 2 else '',
                'serving': server == 2,
            },
        ],
        'scoreSummary': score_summary,
    }


def _odds_for_match(match_id: str) -> tuple[float, float, float, float]:
    digest = hashlib.sha256((match_id or 'tennis').encode('utf-8')).digest()
    return DEFAULT_ODDS_PAIR_POOL[digest[0] % len(DEFAULT_ODDS_PAIR_POOL)]


def to_binary_market(match: Dict[str, Any]) -> Dict[str, Any]:
    """Map a normalized Tennis match to User Panel BinaryMarket schema."""
    players = match.get('players') or []
    p1 = players[0] if len(players) > 0 else {'name': 'Player 1'}
    p2 = players[1] if len(players) > 1 else {'name': 'Player 2'}
    b1, l1, b2, l2 = _odds_for_match(match.get('id', ''))
    event_id = f"ten-{match['id']}"
    is_finished = match.get('matchState') == 'finished'
    market_note = match.get('scoreSummary') or match.get('round') or match.get('status') or 'Match Odds'

    return {
        'eventId': event_id,
        'eventName': match.get('name') or f"{p1['name']} vs {p2['name']}",
        'sportId': 'tennis',
        'sportName': 'Tennis',
        'competitionId': f"comp-{match.get('tournamentId') or 'tennis'}",
        'competitionName': match.get('tournament') or 'Tennis Tour',
        'openDate': str(match.get('dateTimeGMT') or ''),
        'inPlay': bool(match.get('inPlay')),
        'status': 'CLOSED' if is_finished else 'OPEN',
        'marketId': f"mkt-{event_id}",
        'marketName': f"Match Odds ({market_note})",
        'hasBookmaker': True,
        'hasFancy': bool(match.get('inPlay')),
        'hasLiveStream': bool(match.get('inPlay')),
        'category': 'Sports',
        'runners': [
            {
                'runnerId': f"run-{event_id}-p1",
                'runnerName': p1['name'],
                'backPrice': b1,
                'backSize': '190k',
                'layPrice': l1,
                'laySize': '140k',
            },
            {
                'runnerId': f"run-{event_id}-p2",
                'runnerName': p2['name'],
                'backPrice': b2,
                'backSize': '160k',
                'layPrice': l2,
                'laySize': '120k',
            },
        ],
    }


def to_admin_sport_event(match: Dict[str, Any]) -> Dict[str, Any]:
    """Map a normalized Tennis match to Admin Panel SportEvent schema."""
    players = match.get('players') or []
    p1_name = players[0]['name'] if len(players) > 0 else 'Player 1'
    p2_name = players[1]['name'] if len(players) > 1 else 'Player 2'
    state = match.get('matchState')
    status_label = 'Live' if state == 'live' else ('Closed' if state == 'finished' else 'Upcoming')
    dt_str = str(match.get('dateTimeGMT') or '').replace('T', ' ')[:16]

    return {
        'id': f"TEN-{match.get('id')}",
        'externalId': match.get('id'),
        'sport': 'Tennis',
        'league': match.get('tournament') or 'Tennis Tour',
        'name': match.get('name') or f"{p1_name} vs {p2_name}",
        'teams': [p1_name, p2_name],
        'startTime': dt_str,
        'status': status_label,
        'inPlay': state == 'live',
        'score': match.get('scoreSummary') or match.get('status') or '',
        'matchedVolume': 0,
    }

