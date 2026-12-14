"""Serializers and mappers for Sportradar Cricket v2 -> User/Admin payloads."""
import hashlib
import re
from typing import Any, Dict, List, Optional

from .constants import BALL_BY_BALL_OUTCOMES, DEFAULT_ODDS_PAIR_POOL


def _slug_id(value: str) -> str:
    return re.sub(r'[^a-z0-9_-]+', '-', str(value or '').lower()).strip('-') or 'cricket-series'


def _competitor_code(comp: Dict[str, Any]) -> str:
    abbr = str(comp.get('abbreviation') or '').strip().upper()
    if abbr:
        return abbr[:6]
    name = re.sub(r'[^A-Za-z0-9 ]+', '', str(comp.get('name') or '')).strip()
    return (''.join(part[0] for part in name.split()[:3]).upper() or 'TBD')[:4]


def _resolve_match_state(raw_status: str) -> str:
    s = str(raw_status or '').strip().lower()
    if s in ('live', 'in_progress', 'inprogress', '1st_innings', '2nd_innings', 'delayed', 'interrupted'):
        return 'live'
    if s in ('closed', 'ended', 'complete', 'completed', 'finished', 'abandoned', 'cancelled'):
        return 'finished'
    return 'upcoming'


def normalize_sportradar_event(
    event: Dict[str, Any],
    status_obj: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Normalize a Sportradar Cricket v2 sport_event (+ optional sport_event_status)."""
    match_id = str(event.get('id') or '').strip()
    status_data = status_obj if isinstance(status_obj, dict) else {}
    raw_status = str(status_data.get('status') or event.get('status') or 'not_started').strip().lower()
    match_status_text = str(status_data.get('match_status') or raw_status or 'Scheduled').replace('_', ' ').title()
    match_state = _resolve_match_state(raw_status)

    competitors = [c for c in (event.get('competitors') or []) if isinstance(c, dict)][:2]
    home_comp = next((c for c in competitors if c.get('qualifier') == 'home'), competitors[0] if len(competitors) > 0 else {})
    away_comp = next((c for c in competitors if c.get('qualifier') == 'away'), competitors[1] if len(competitors) > 1 else {})

    home_scores: List[str] = []
    away_scores: List[str] = []
    scores_list: List[Dict[str, Any]] = []
    current_inning = status_data.get('current_inning')
    display_overs = status_data.get('display_overs')
    period_scores = [p for p in (status_data.get('period_scores') or []) if isinstance(p, dict)]

    for p in period_scores:
        p_num = p.get('number')
        disp = str(p.get('display_score') or '').strip()
        h_runs = p.get('home_score')
        a_runs = p.get('away_score')
        h_wkts = p.get('home_wickets')
        a_wkts = p.get('away_wickets')

        is_current = current_inning is not None and p_num == current_inning
        ov_str = f" ({display_overs} ov)" if (is_current and display_overs is not None) else ''

        if (a_runs or 0) > 0 or a_wkts is not None or (
            is_current and 'away' in str(status_data.get('match_status') or '').lower()
        ):
            score_label = disp or (f"{a_runs}/{a_wkts}" if a_wkts is not None else str(a_runs or 0))
            away_scores.append(f"{score_label}{ov_str}")
            scores_list.append({
                'inning': f"{away_comp.get('name') or 'Away'} Inning {p_num or ''}".strip(),
                'runs': a_runs,
                'wickets': a_wkts,
                'overs': display_overs if is_current else None,
            })

        if (h_runs or 0) > 0 or h_wkts is not None or (
            is_current and 'home' in str(status_data.get('match_status') or '').lower()
        ):
            score_label = disp or (f"{h_runs}/{h_wkts}" if h_wkts is not None else str(h_runs or 0))
            home_scores.append(f"{score_label}{ov_str}")
            scores_list.append({
                'inning': f"{home_comp.get('name') or 'Home'} Inning {p_num or ''}".strip(),
                'runs': h_runs,
                'wickets': h_wkts,
                'overs': display_overs if is_current else None,
            })

    if not period_scores and status_data.get('display_score'):
        ov_str = f" ({display_overs} ov)" if display_overs is not None else ''
        summary_txt = f"{status_data.get('display_score')}{ov_str}"
        if 'away' in str(status_data.get('match_status') or '').lower():
            away_scores.append(summary_txt)
        else:
            home_scores.append(summary_txt)

    teams: List[Dict[str, str]] = []
    for comp in competitors:
        is_home = comp.get('id') == home_comp.get('id')
        score_str = ' & '.join(home_scores if is_home else away_scores)
        teams.append({
            'id': str(comp.get('id') or ''),
            'name': str(comp.get('name') or 'TBD'),
            'shortName': _competitor_code(comp),
            'logo': '',
            'score': score_str,
        })

    score_summary_parts = [f"{t['shortName']}: {t['score']}" for t in teams if t.get('score')]
    score_summary = ' | '.join(score_summary_parts)

    tournament = event.get('tournament') or {}
    season = event.get('season') or {}
    venue_obj = event.get('venue') or {}
    series_name = str(season.get('name') or tournament.get('name') or 'International Cricket')
    match_type = str(tournament.get('type') or 'T20').upper()

    t1_name = teams[0]['name'] if len(teams) > 0 else 'Team A'
    t2_name = teams[1]['name'] if len(teams) > 1 else 'Team B'

    return {
        'id': match_id,
        'name': f"{t1_name} vs {t2_name}",
        'matchType': match_type,
        'series': series_name,
        'seriesId': str(season.get('id') or tournament.get('id') or _slug_id(series_name)),
        'venue': str(venue_obj.get('name') or venue_obj.get('city_name') or ''),
        'dateTimeGMT': str(event.get('scheduled') or ''),
        'status': match_status_text,
        'matchState': match_state,
        'inPlay': match_state == 'live',
        'teams': teams,
        'scores': scores_list,
        'scoreSummary': score_summary,
    }


def normalize_sportradar_timeline(
    timeline_raw: List[Dict[str, Any]],
    status_obj: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Extract recent ball-by-ball deliveries and build the nextBallMarket payload."""
    deliveries: List[Dict[str, Any]] = []
    for item in timeline_raw or []:
        if not isinstance(item, dict):
            continue
        if str(item.get('type') or '').lower() != 'ball':
            continue
        batting = item.get('batting_params') or {}
        bowling = item.get('bowling_params') or {}
        striker = (batting.get('striker') or {}).get('name') or ''
        non_striker = (batting.get('non_striker') or {}).get('name') or ''
        bowler = (bowling.get('bowler') or {}).get('name') or ''
        runs_scored = batting.get('runs_scored')
        extra_runs = bowling.get('extra_runs_conceded')
        wicket_info = item.get('wicket') or item.get('dismissal')

        deliveries.append({
            'id': str(item.get('id') or ''),
            'inning': item.get('inning'),
            'overNumber': item.get('over_number'),
            'ballNumber': item.get('ball_number'),
            'displayOvers': str(item.get('display_overs') or ''),
            'displayScore': str(item.get('display_score') or ''),
            'runsScored': runs_scored if runs_scored is not None else 0,
            'extraRuns': extra_runs if extra_runs is not None else 0,
            'isBoundary': bool(batting.get('hit_to_boundary')),
            'isWicket': bool(wicket_info),
            'striker': striker,
            'nonStriker': non_striker,
            'bowler': bowler,
            'time': str(item.get('time') or ''),
        })

    recent = list(reversed(deliveries[-24:]))

    status_data = status_obj if isinstance(status_obj, dict) else {}
    current_inning = int(status_data.get('current_inning') or (deliveries[-1]['inning'] if deliveries else 1) or 1)
    if deliveries:
        last = deliveries[-1]
        ov_num = int(last.get('overNumber') or 1)
        b_num = int(last.get('ballNumber') or 0)
        if b_num >= 6:
            next_over_display = f"{ov_num}.1"
            next_over = ov_num + 1
            next_ball = 1
        else:
            next_over_display = f"{max(0, ov_num - 1)}.{b_num + 1}"
            next_over = ov_num
            next_ball = b_num + 1
    else:
        next_over = 1
        next_ball = 1
        next_over_display = '0.1'

    next_ball_market = {
        'inning': current_inning,
        'nextOverNumber': next_over,
        'nextBallNumber': next_ball,
        'nextBallLabel': f"Inning {current_inning} • Ball {next_over_display}",
        'options': [dict(opt) for opt in BALL_BY_BALL_OUTCOMES],
    }

    return {
        'timeline': recent,
        'nextBallMarket': next_ball_market,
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
        'id': f"CRIC-{str(match.get('id') or '')[:14]}",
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
