"""Constants for API-Football (API-Sports v3) integration."""

CACHE_KEY_TODAY_FIXTURES = 'football:today_fixtures:v1:'
CACHE_KEY_FIXTURE_DETAIL_PREFIX = 'football:fixture_detail:v1:'
STALE_CACHE_TTL_SECONDS = 3600
FIXTURE_DETAIL_CACHE_TTL_SECONDS = 30

DEFAULT_TIMEOUT_SECONDS = 12
DEFAULT_MATCH_LIMIT = 50
MAX_MATCH_LIMIT = 150

LIVE_STATUS_CODES = frozenset({'1H', 'HT', '2H', 'ET', 'BT', 'P', 'LIVE', 'INT', 'SUSP'})
FINISHED_STATUS_CODES = frozenset({'FT', 'AET', 'PEN', 'ABD', 'AWD', 'WO', 'CANC'})

DEFAULT_ODDS_PAIR_POOL = (
    (1.72, 1.76, 2.32, 2.38),
    (1.85, 1.89, 2.14, 2.20),
    (1.58, 1.62, 2.60, 2.68),
    (1.94, 1.98, 2.02, 2.08),
    (1.64, 1.68, 2.44, 2.50),
)

