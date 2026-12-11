"""Constants for Live Tennis API v1 integration."""

CACHE_KEY_MATCHES = 'tennis:matches:v1'
CACHE_KEY_MATCH_DETAIL_PREFIX = 'tennis:match_detail:v1:'
STALE_CACHE_TTL_SECONDS = 3600
MATCH_DETAIL_CACHE_TTL_SECONDS = 25

DEFAULT_TIMEOUT_SECONDS = 12
DEFAULT_MATCH_LIMIT = 50
MAX_MATCH_LIMIT = 150

DEFAULT_ODDS_PAIR_POOL = (
    (1.66, 1.70, 2.42, 2.48),
    (1.80, 1.84, 2.18, 2.24),
    (1.54, 1.58, 2.72, 2.80),
    (1.92, 1.96, 2.04, 2.10),
    (1.75, 1.79, 2.28, 2.34),
)

