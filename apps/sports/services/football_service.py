"""
Football Provider Service Interface.

All previous third-party Football API integrations have been removed.
This service preserves a clean provider structure without making external calls
or generating fake fixtures, scores, odds, or statistics.
"""
from typing import Any, Dict

from .cricket_service import SportsProviderError

FOOTBALL_UNAVAILABLE_NOTICE = (
    'Football live data is currently unavailable: previous third-party Football API '
    'integrations have been removed, and no authorized external Football provider is '
    'configured yet.'
)

FOOTBALL_CAPABILITIES = {
    'oddsSupported': False,
    'resultsSupported': False,
    'liveScoreSupported': False,
    'matchClockSupported': False,
    'halvesStatusSupported': False,
    'matchEventsSupported': False,
    'statisticsSupported': False,
    'notice': FOOTBALL_UNAVAILABLE_NOTICE,
}


class FootballProviderService:
    """Placeholder provider layer awaiting an authorized Football data & odds API."""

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
            'sport': 'football',
            'sportId': None,
            'providerName': 'Unconfigured',
            'providerAvailable': False,
            'competitions': [],
            'matches': [],
            'capabilities': {
                **FOOTBALL_CAPABILITIES,
                'videoStreamSupported': VideoStreamingService.is_streaming_enabled(),
            },
            'notice': FOOTBALL_UNAVAILABLE_NOTICE,
        }

    @classmethod
    def get_match_detail(cls, event_id: str, refresh: bool = False) -> Dict[str, Any]:
        raise SportsProviderError(
            FOOTBALL_UNAVAILABLE_NOTICE,
            code='PROVIDER_UNCONFIGURED',
            status_code=503,
        )
