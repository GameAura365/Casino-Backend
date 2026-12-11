"""Serializers and mappers for API-Football fixtures -> User/Admin payloads."""
import hashlib
import re
from typing import Any, Dict

from .constants import DEFAULT_ODDS_PAIR_POOL, FINISHED_STATUS_CODES, LIVE_STATUS_CODES


def _slug_id(value: str) -> str:
    return re.sub(r'[^a-z0-9_-]+', '-', str(value or '').lower()).strip('-') or 'football-league'


def normalize_fixture(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize an API-Football fixture entry."""
    fixture = raw.get('fixture') or {}
    league = raw.get('league') or {}
    teams = raw.get('teams') or {}
    goals = raw.get('goals') or {}
    score = raw.get('score') or {}

    home = teams.get('home') or {}
    away = teams.get('away') or {}
    status_obj = fixture.get('status') or {}
    venue_obj = fixture.get('venue') or {}

    short_code = str(status_obj.get('short') or 'NS').strip().upper()
    long_status = str(status_obj.get('long') or short_code).strip()
    elapsed = status_obj.get('elapsed')

    if short_code in LIVE_STATUS_CODES:
        match_state = 'live'
    elif short_code in FINISHED_STATUS_CODES:
        match_state = 'finished'
    else:
        match_state = 'upcoming'

    home_name = str(home.get('name') or 'Home Team')
    away_name = str(away.get('name') or 'Away Team')
    home_goals = goals.get('home')
    away_goals = goals.get('away')

    has_goals = home_goals is not None and away_goals is not None
    score_line = f"{home_goals} - {away_goals}" if has_goals else ''
    if match_state == 'live' and elapsed is not None:
        status_text = f"{short_code} {elapsed}' ({score_line})" if score_line else f"{short_code} {elapsed}'"
    elif score_line:
        status_text = f"{long_status} ({score_line})"
    else:
        status_text = long_status

    score_summary = ''
    if has_goals:
        score_summary = f"{home_name} {home_goals} - {away_goals} {away_name}"
        if match_state == 'live' and elapsed is not None:
            score_summary = f"{score_summary} ({elapsed}')"

    fixture_id = str(fixture.get('id') or '')
    league_name = str(league.get('name') or 'Football League')
    country = str(league.get('country') or '')
    full_league = f"{country} - {league_name}" if country and country.lower() not in league_name.lower() else league_name
    venue_parts = [str(venue_obj.get('name') or '').strip(), str(venue_obj.get('city') or '').strip()]
    venue_str = ', '.join(p for p in venue_parts if p)

    ht = score.get('halftime') or {}
    ft = score.get('fulltime') or {}

    return {
        'id': fixture_id,
        'name': f"{home_name} vs {away_name}",
        'league': full_league,
        'leagueId': str(league.get('id') or _slug_id(full_league)),
        'leagueLogo': str(league.get('logo') or ''),
        'country': country,
        'round': str(league.get('round') or ''),
        'venue': venue_str,
        'dateTimeGMT': str(fixture.get('date') or ''),
        'status': status_text,
        'statusShort': short_code,
        'elapsed': elapsed,
        'matchState': match_state,
        'inPlay': match_state == 'live',
        'teams': [
            {
                'id': home.get('id'),
                'name': home_name,
                'logo': str(home.get('logo') or ''),
                'goals': home_goals,
                'winner': home.get('winner'),
            },
            {
                'id': away.get('id'),
                'name': away_name,
                'logo': str(away.get('logo') or ''),
                'goals': away_goals,
                'winner': away.get('winner'),
            },
        ],
        'halftime': {'home': ht.get('home'), 'away': ht.get('away')},
        'fulltime': {'home': ft.get('home'), 'away': ft.get('away')},
        'scoreSummary': score_summary,
    }


def _odds_for_match(match_id: str) -> tuple[float, float, float, float]:
    digest = hashlib.sha256((match_id or 'football').encode('utf-8')).digest()
    return DEFAULT_ODDS_PAIR_POOL[digest[0] % len(DEFAULT_ODDS_PAIR_POOL)]


def to_binary_market(match: Dict[str, Any]) -> Dict[str, Any]:
    """Map a normalized Football match to User Panel BinaryMarket schema."""
    teams = match.get('teams') or []
    home = teams[0] if len(teams) > 0 else {'name': 'Home Team'}
    away = teams[1] if len(teams) > 1 else {'name': 'Away Team'}
    b1, l1, b2, l2 = _odds_for_match(match.get('id', ''))
    event_id = f"foot-{match['id']}"
    is_finished = match.get('matchState') == 'finished'
    market_note = match.get('scoreSummary') or match.get('status') or 'Match Odds'

    return {
        'eventId': event_id,
        'eventName': match.get('name') or f"{home['name']} vs {away['name']}",
        'sportId': 'football',
        'sportName': 'Football',
        'competitionId': f"comp-{match.get('leagueId') or 'football'}",
        'competitionName': match.get('league') or 'Football League',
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
                'runnerId': f"run-{event_id}-home",
                'runnerName': home['name'],
                'backPrice': b1,
                'backSize': '420k',
                'layPrice': l1,
                'laySize': '310k',
            },
            {
                'runnerId': f"run-{event_id}-away",
                'runnerName': away['name'],
                'backPrice': b2,
                'backSize': '280k',
                'layPrice': l2,
                'laySize': '210k',
            },
        ],
    }


def to_admin_sport_event(match: Dict[str, Any]) -> Dict[str, Any]:
    """Map a normalized Football match to Admin Panel SportEvent schema."""
    teams = match.get('teams') or []
    t1_name = teams[0]['name'] if len(teams) > 0 else 'Home'
    t2_name = teams[1]['name'] if len(teams) > 1 else 'Away'
    state = match.get('matchState')
    status_label = 'Live' if state == 'live' else ('Closed' if state == 'finished' else 'Upcoming')
    dt_str = str(match.get('dateTimeGMT') or '').replace('T', ' ')[:16]

    return {
        'id': f"FOOT-{match.get('id')}",
        'externalId': match.get('id'),
        'sport': 'Football',
        'league': match.get('league') or 'Football',
        'name': match.get('name') or f"{t1_name} vs {t2_name}",
        'teams': [t1_name, t2_name],
        'startTime': dt_str,
        'status': status_label,
        'inPlay': state == 'live',
        'score': match.get('scoreSummary') or match.get('status') or '',
        'matchedVolume': 0,
    }

