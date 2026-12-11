"""Constants for the CricketData (CricAPI) integration."""

CACHE_KEY_CURRENT_MATCHES = 'cricket:current_matches:v1'
CACHE_KEY_CRIC_SCORE = 'cricket:cric_score:v1'
CACHE_KEY_MATCH_INFO_PREFIX = 'cricket:match_info:v1:'
STALE_CACHE_TTL_SECONDS = 3600
CRIC_SCORE_CACHE_TTL_SECONDS = 180
MATCH_INFO_CACHE_TTL_SECONDS = 25

DEFAULT_TIMEOUT_SECONDS = 12
DEFAULT_MATCH_LIMIT = 50
MAX_MATCH_LIMIT = 150

DEFAULT_ODDS_PAIR_POOL = (
    (1.62, 1.66, 2.48, 2.54),
    (1.78, 1.82, 2.22, 2.28),
    (1.90, 1.94, 2.06, 2.12),
    (1.52, 1.56, 2.78, 2.86),
    (1.85, 1.89, 2.14, 2.20),
)

