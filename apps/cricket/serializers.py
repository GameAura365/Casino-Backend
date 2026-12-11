"""Serializers and mappers for CricketData matches -> User/Admin payloads."""
import hashlib
import re
from typing import Any, Dict, List

from .constants import DEFAULT_ODDS_PAIR_POOL

TEAM_CODE_RE = re.compile(r'\s*\[([A-Za-z0-9]{2,6})\]\s*$')


def _extract_team_name_and_code(raw_name: str) -> tuple[str, str]:
    text = str(raw_name or '').strip()
    match = TEAM_CODE_RE.search(text)
    if match:
        code = match.group(1).upper()
        name = TEAM_CODE_RE.sub('', text).strip()
        return name or code, code
    clean = re.sub(r'[^A-Za-z0-9 ]+', '', text).strip()
    short = ''.join(part[0] for part in clean.split()[:3]).upper() if clean else 'TBD'
    return text or 'TBD', short[:4] or 'TBD'


def _slug_id(value: str) -> str:
    return re.sub(r'[^a-z0-9_-]+', '-', str(value or '').lower()).strip('-') or 'cricket-series'


def _build_score_summary(scores: List[Dict[str, Any]]) -> str:
    parts: List[str] = []
    for item in scores[:2]:
        inning = str(item.get('inning') or '').strip()
        runs = item.get('r')
        wickets = item.get('w')
        overs = item.get('o')
        if runs is None:
            continue
        score_text = f"{runs}/{wickets}" if wickets is not None else f"{runs}"
        if overs is not None:
            score_text = f"{score_text} ({overs} ov)"
        label = inning.split(' Inning')[0].strip().title() if inning else ''
        parts.append(f"{label}: {score_text}".strip() if label else score_text)
    return ' | '.join(parts)


def normalize_current_match(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize an entry from CricAPI /v1/currentMatches."""
    match_id = str(raw.get('id') or '').strip()
    teams_raw = [str(t) for t in (raw.get('teams') or []) if t]
    team_info_raw = raw.get('teamInfo') or []
    team_info_by_name = {
        str(ti.get('name') or '').strip().lower(): ti
        for ti in team_info_raw
        if isinstance(ti, dict)
    }

    teams: List[Dict[str, str]] = []
    for t_name in teams_raw[:2]:
        info = team_info_by_name.get(t_name.lower(), {})
        clean_name, derived_short = _extract_team_name_and_code(t_name)
        teams.append({
            'name': clean_name,
            'shortName': str(info.get('shortname') or derived_short),
            'logo': str(info.get('img') or ''),
            'score': '',
        })

    scores: List[Dict[str, Any]] = []
    team_innings: List[List[str]] = [[] for _ in teams]
    for s in (raw.get('score') or []):
        if not isinstance(s, dict):
            continue
        inning_name = str(s.get('inning') or '')
        entry = {
            'inning': inning_name,
            'runs': s.get('r'),
            'wickets': s.get('w'),
            'overs': s.get('o'),
        }
        scores.append(entry)
        inning_prefix = inning_name.split(' Inning')[0].strip().lower()
        target_part = inning_prefix.split(',')[-1].strip() if ',' in inning_prefix else inning_prefix
        score_txt = f"{s.get('r')}/{s.get('w')}" if s.get('w') is not None else f"{s.get('r')}"
        if s.get('o') is not None:
            score_txt += f" ({s.get('o')} ov)"

        matched_idx = None
        for idx, team in enumerate(teams):
            t_low = team['name'].lower()
            if t_low == target_part or t_low in target_part:
                matched_idx = idx
                break
        if matched_idx is None:
            for idx, team in enumerate(teams):
                if team['name'].lower() in inning_prefix:
                    matched_idx = idx
                    break
        if matched_idx is not None:
            team_innings[matched_idx].append(score_txt)

    for idx, team in enumerate(teams):
        if team_innings[idx]:
            team['score'] = ' & '.join(team_innings[idx])

    started = bool(raw.get('matchStarted'))
    ended = bool(raw.get('matchEnded'))
    if ended:
        match_state = 'finished'
    elif started:
        match_state = 'live'
    else:
        match_state = 'upcoming'

    name = str(raw.get('name') or ' vs '.join(t['name'] for t in teams) or 'Cricket Match')
    series_parts = [p.strip() for p in name.split(',')]
    derived_series = series_parts[-1] if len(series_parts) >= 2 else str(raw.get('venue') or 'International Cricket')

    score_summary = _build_score_summary(raw.get('score') or [])

    return {
        'id': match_id,
        'name': name,
        'matchType': str(raw.get('matchType') or 't20').upper(),
        'series': str(raw.get('series') or derived_series),
        'seriesId': str(raw.get('series_id') or _slug_id(derived_series)),
        'venue': str(raw.get('venue') or ''),
        'dateTimeGMT': str(raw.get('dateTimeGMT') or raw.get('date') or ''),
        'status': str(raw.get('status') or ''),
        'matchState': match_state,
        'inPlay': match_state == 'live',
        'teams': teams,
        'scores': scores,
        'scoreSummary': score_summary,
    }


def normalize_cric_score(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize an entry from CricAPI /v1/cricScore."""
    match_id = str(raw.get('id') or '').strip()
    t1_name, t1_code = _extract_team_name_and_code(str(raw.get('t1') or 'Team 1'))
    t2_name, t2_code = _extract_team_name_and_code(str(raw.get('t2') or 'Team 2'))
    t1s = str(raw.get('t1s') or '').strip()
    t2s = str(raw.get('t2s') or '').strip()

    ms = str(raw.get('ms') or '').strip().lower()
    if ms == 'live':
        match_state = 'live'
    elif ms == 'result':
        match_state = 'finished'
    else:
        match_state = 'upcoming'

    series = str(raw.get('series') or 'Cricket Series')
    score_parts = []
    if t1s:
        score_parts.append(f"{t1_code}: {t1s}")
    if t2s:
        score_parts.append(f"{t2_code}: {t2s}")
    score_summary = ' | '.join(score_parts)

    return {
        'id': match_id,
        'name': f"{t1_name} vs {t2_name}",
        'matchType': str(raw.get('matchType') or 't20').upper(),
        'series': series,
        'seriesId': _slug_id(series),
        'venue': '',
        'dateTimeGMT': str(raw.get('dateTimeGMT') or ''),
        'status': str(raw.get('status') or ''),
        'matchState': match_state,
        'inPlay': match_state == 'live',
        'teams': [
            {
                'name': t1_name,
                'shortName': t1_code,
                'logo': str(raw.get('t1img') or ''),
                'score': t1s,
            },
            {
                'name': t2_name,
                'shortName': t2_code,
                'logo': str(raw.get('t2img') or ''),
                'score': t2s,
            },
        ],
        'scores': [],
        'scoreSummary': score_summary,
    }


def _odds_for_match(match_id: str) -> tuple[float, float, float, float]:
    digest = hashlib.sha256((match_id or 'cricket').encode('utf-8')).digest()
    return DEFAULT_ODDS_PAIR_POOL[digest[0] % len(DEFAULT_ODDS_PAIR_POOL)]


def to_binary_market(match: Dict[str, Any]) -> Dict[str, Any]:
    """Map a normalized cricket match to the User Panel BinaryMarket schema."""
    teams = match.get('teams') or []
    t1 = teams[0] if len(teams) > 0 else {'name': 'Team A', 'shortName': 'TA'}
    t2 = teams[1] if len(teams) > 1 else {'name': 'Team B', 'shortName': 'TB'}

    b1, l1, b2, l2 = _odds_for_match(match.get('id', ''))
    score_summary = match.get('scoreSummary') or match.get('status') or 'Match Odds'
    open_date = str(match.get('dateTimeGMT') or '')
    if open_date and not open_date.endswith('Z') and '+' not in open_date:
        open_date = f"{open_date}Z" if 'T' in open_date else open_date

    event_id = f"cric-{match['id']}"
    is_finished = match.get('matchState') == 'finished'

    return {
        'eventId': event_id,
        'eventName': match.get('name') or f"{t1['name']} vs {t2['name']}",
        'sportId': 'cricket',
        'sportName': 'Cricket',
        'competitionId': f"comp-{match.get('seriesId') or 'cricket'}",
        'competitionName': match.get('series') or 'International Cricket',
        'openDate': open_date,
        'inPlay': bool(match.get('inPlay')),
        'status': 'CLOSED' if is_finished else 'OPEN',
        'marketId': f"mkt-{event_id}",
        'marketName': f"Match Odds ({score_summary})",
        'hasBookmaker': True,
        'hasFancy': bool(match.get('inPlay')),
        'hasLiveStream': bool(match.get('inPlay')),
        'category': 'Sports',
        'runners': [
            {
                'runnerId': f"run-{event_id}-1",
                'runnerName': t1['name'],
                'backPrice': b1,
                'backSize': '250k',
                'layPrice': l1,
                'laySize': '180k',
            },
            {
                'runnerId': f"run-{event_id}-2",
                'runnerName': t2['name'],
                'backPrice': b2,
                'backSize': '210k',
                'layPrice': l2,
                'laySize': '150k',
            },
        ],
    }


def to_admin_sport_event(match: Dict[str, Any]) -> Dict[str, Any]:
    """Map a normalized cricket match to the Admin Panel SportEvent schema."""
    teams = match.get('teams') or []
    t1_name = teams[0]['name'] if len(teams) > 0 else 'Team A'
    t2_name = teams[1]['name'] if len(teams) > 1 else 'Team B'
    state = match.get('matchState')
    status_label = 'Live' if state == 'live' else ('Closed' if state == 'finished' else 'Upcoming')
    dt_str = str(match.get('dateTimeGMT') or '').replace('T', ' ')[:16]

    return {
        'id': f"CRIC-{str(match.get('id') or '')[:12]}",
        'externalId': match.get('id'),
        'sport': 'Cricket',
        'league': match.get('series') or 'Cricket Series',
        'name': match.get('name') or f"{t1_name} vs {t2_name}",
        'teams': [t1_name, t2_name],
        'startTime': dt_str,
        'status': status_label,
        'inPlay': state == 'live',
        'score': match.get('scoreSummary') or match.get('status') or '',
        'matchedVolume': 0,
        'matchType': match.get('matchType') or 'T20',
    }

