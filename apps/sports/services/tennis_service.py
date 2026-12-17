"""
Tennis Provider Service Interface.

All previous third-party Tennis API integrations have been removed.
This service preserves a clean provider structure without making external calls
or generating fake matches, set scores, rankings, or odds.
"""
from typing import Any, Dict

from .cricket_service import SportsProviderError

TENNIS_UNAVAILABLE_NOTICE = (
    'Tennis live data is currently unavailable: previous third-party Tennis API '
    'integrations have been removed, and no authorized external Tennis provider is '
    'configured yet.'
)

TENNIS_CAPABILITIES = {
    'oddsSupported': False,
    'resultsSupported': False,
    'liveScoreSupported': False,
    'setGameScoresSupported': False,
    'pointByPointSupported': False,
    'serverInfoSupported': False,
    'statisticsSupported': False,
    'notice': TENNIS_UNAVAILABLE_NOTICE,
}


class TennisProviderService:
    """Placeholder provider layer awaiting an authorized Tennis data & odds API."""

    @staticmethod
    def is_configured() -> bool:
        return False

    @classmethod
    def get_matches(
        cls,
        *,
        competition_id: str = '',
        tournament: str = '',
        status_filter: str = 'all',
        refresh: bool = False,
    ) -> Dict[str, Any]:
        from .streaming_service import VideoStreamingService

        return {
            'sport': 'tennis',
            'sportId': None,
            'providerName': 'Unconfigured',
            'providerAvailable': False,
            'competitions': [],
            'matches': [],
            'capabilities': {
                **TENNIS_CAPABILITIES,
                'videoStreamSupported': VideoStreamingService.is_streaming_enabled(),
            },
            'notice': TENNIS_UNAVAILABLE_NOTICE,
        }

    @classmethod
    def get_match_detail(cls, event_id: str, refresh: bool = False) -> Dict[str, Any]:
        raise SportsProviderError(
            TENNIS_UNAVAILABLE_NOTICE,
            code='PROVIDER_UNCONFIGURED',
            status_code=503,
        )
