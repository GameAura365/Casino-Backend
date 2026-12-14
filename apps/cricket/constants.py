"""Constants for the Sportradar Cricket v2 integration and cricket betting."""

CACHE_KEY_LIVE_SCHEDULE = 'cricket:sr_live_schedule:v2'
CACHE_KEY_DAILY_SCHEDULE_PREFIX = 'cricket:sr_daily_schedule:v2:'
CACHE_KEY_DAILY_RESULTS_PREFIX = 'cricket:sr_daily_results:v2:'
CACHE_KEY_MATCH_SUMMARY_PREFIX = 'cricket:sr_match_summary:v2:'
CACHE_KEY_MATCH_TIMELINE_PREFIX = 'cricket:sr_match_timeline:v2:'

STALE_CACHE_TTL_SECONDS = 3600
MATCH_SUMMARY_CACHE_TTL_SECONDS = 25
MATCH_TIMELINE_CACHE_TTL_SECONDS = 15

DEFAULT_TIMEOUT_SECONDS = 12
DEFAULT_MATCH_LIMIT = 50
MAX_MATCH_LIMIT = 150
LIVE_SUMMARY_ENRICH_CAP = 8

DEFAULT_ODDS_PAIR_POOL = (
    (1.62, 1.66, 2.48, 2.54),
    (1.78, 1.82, 2.22, 2.28),
    (1.90, 1.94, 2.06, 2.12),
    (1.52, 1.56, 2.78, 2.86),
    (1.85, 1.89, 2.14, 2.20),
)

BALL_BY_BALL_OUTCOMES = (
    {'key': 'DOT', 'label': 'Dot Ball (0 Runs)', 'shortLabel': '0 (Dot)', 'odds': 2.10},
    {'key': 'RUN_1', 'label': '1 Run', 'shortLabel': '1 Run', 'odds': 2.40},
    {'key': 'RUN_2_3', 'label': '2 or 3 Runs', 'shortLabel': '2/3 Runs', 'odds': 3.60},
    {'key': 'FOUR', 'label': 'Boundary Four (4)', 'shortLabel': '4 Runs', 'odds': 4.50},
    {'key': 'SIX', 'label': 'Maximum Six (6)', 'shortLabel': '6 Runs', 'odds': 7.50},
    {'key': 'WICKET', 'label': 'Wicket Fall', 'shortLabel': 'Wicket', 'odds': 6.00},
)
