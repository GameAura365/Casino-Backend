"""
REST API Views for:
1. Sports Data Providers:
   - Cricket: Cricket Database API (`https://api.cricketdatabase.com/v1`)
   - Football & Tennis: Placeholder provider interfaces (no external feed configured)
2. Sports Bet Placement & Settlement (/api/sports/bets/*)
3. Authorized Video Streaming via Genius Sports Video-v3 (/api/sports/events/*)
"""
from decimal import Decimal, InvalidOperation
import logging

from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdminRole
from core.utils import standard_response

from .serializers import SportsBetSerializer, SportsEventSerializer
from .services import (
    CricketDatabaseService,
    FootballProviderService,
    SportsBetError,
    SportsBettingService,
    SportsProviderError,
    TennisProviderService,
    VideoStreamingError,
    VideoStreamingService,
)

logger = logging.getLogger('apps.sports')

SPORT_SERVICE_MAP = {
    'cricket': CricketDatabaseService,
    'football': FootballProviderService,
    'tennis': TennisProviderService,
}


def _no_cache(response):
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response['Pragma'] = 'no-cache'
    return response


def _is_truthy(raw_val) -> bool:
    return str(raw_val or '').strip().lower() in ('1', 'true', 'yes', 'on')


def _provider_error_response(exc: SportsProviderError):
    return _no_cache(
        standard_response(
            success=False,
            message=exc.message,
            errors={'code': exc.code, **exc.details},
            status_code=exc.status_code,
        )
    )


class SportsProvidersStatusView(APIView):
    """GET /api/sports/providers/status/ — Health & configuration overview without exposing secrets."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_events'

    def get(self, request):
        cricket_status = None
        cricket_error = None
        try:
            cricket_status = CricketDatabaseService.get_status(
                refresh=_is_truthy(request.query_params.get('refresh'))
            )
        except SportsProviderError as exc:
            cricket_error = exc.message

        return _no_cache(
            standard_response(
                data={
                    'providers': [
                        {
                            'sport': 'cricket',
                            'providerName': 'Cricket Database',
                            'configured': CricketDatabaseService.is_configured(),
                            'available': cricket_error is None,
                            'statusSummary': cricket_status,
                            'rateLimit': CricketDatabaseService.get_cached_rate_meta(),
                            'notice': cricket_error,
                        },
                        {
                            'sport': 'football',
                            'providerName': 'Unconfigured',
                            'configured': FootballProviderService.is_configured(),
                            'available': False,
                            'notice': 'Live Football API provider not configured.',
                        },
                        {
                            'sport': 'tennis',
                            'providerName': 'Unconfigured',
                            'configured': TennisProviderService.is_configured(),
                            'available': False,
                            'notice': 'Live Tennis API provider not configured.',
                        },
                    ],
                    'videoStreaming': VideoStreamingService.get_stream_config(),
                },
                message='Sports provider status retrieved successfully.',
            )
        )


class CricketUsageView(APIView):
    """GET /api/sports/cricket/usage/ — Returns Cricket Database key plan & daily quota (0 quota cost)."""

    permission_classes = [AllowAny]

    def get(self, request):
        try:
            usage = CricketDatabaseService.get_usage()
        except SportsProviderError as exc:
            return _provider_error_response(exc)
        return _no_cache(standard_response(data=usage, message='Cricket Database usage retrieved successfully.'))


class CricketSearchView(APIView):
    """GET /api/sports/cricket/search/?q=... — Search Cricket Database players, teams, venues, competitions."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_events'

    def get(self, request):
        q = str(request.query_params.get('q') or '').strip()
        refresh = _is_truthy(request.query_params.get('refresh'))
        try:
            results = CricketDatabaseService.search_entities(q, refresh=refresh)
        except SportsProviderError as exc:
            return _provider_error_response(exc)
        return _no_cache(standard_response(data=results, message='Cricket search completed successfully.'))


class CricketPlayerStatsView(APIView):
    """GET /api/sports/cricket/players/<player_slug>/ — Player profile & career format statistics."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_events'

    def get(self, request, player_slug: str):
        refresh = _is_truthy(request.query_params.get('refresh'))
        try:
            stats = CricketDatabaseService.get_player_stats(player_slug, refresh=refresh)
        except SportsProviderError as exc:
            return _provider_error_response(exc)
        return _no_cache(standard_response(data=stats, message='Cricket player statistics retrieved successfully.'))


class SportMatchListView(APIView):
    """
    GET /api/sports/<sport>/
    Parameterized view for Cricket (Cricket Database), Football, and Tennis match feeds.
    """

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_events'
    sport_key = 'cricket'

    def get(self, request):
        service = SPORT_SERVICE_MAP.get(self.sport_key)
        if service is None:
            return standard_response(
                success=False,
                message=f"Unsupported sport '{self.sport_key}'.",
                status_code=404,
            )

        kwargs = {
            'competition_id': str(request.query_params.get('competition_id') or '').strip(),
            'tournament': str(request.query_params.get('tournament') or '').strip(),
            'status_filter': str(request.query_params.get('status') or 'all').strip(),
            'refresh': _is_truthy(request.query_params.get('refresh')),
        }
        if self.sport_key == 'cricket':
            kwargs['tier_filter'] = str(request.query_params.get('tier') or 'all').strip()

        try:
            payload = service.get_matches(**kwargs)
        except SportsProviderError as exc:
            return _provider_error_response(exc)

        return _no_cache(
            standard_response(
                data=payload,
                message=f'{self.sport_key.title()} matches retrieved successfully.',
            )
        )


class SportMatchDetailView(APIView):
    """GET /api/sports/<sport>/<event_id>/ — Retrieves normalized match details."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_events'
    sport_key = 'cricket'

    def get(self, request, event_id: str):
        service = SPORT_SERVICE_MAP.get(self.sport_key)
        if service is None:
            return standard_response(
                success=False,
                message=f"Unsupported sport '{self.sport_key}'.",
                status_code=404,
            )

        refresh = _is_truthy(request.query_params.get('refresh'))
        try:
            if self.sport_key == 'cricket':
                include_deliveries = str(request.query_params.get('include_deliveries') or '1').strip() != '0'
                payload = service.get_match_detail(
                    event_id,
                    refresh=refresh,
                    include_deliveries=include_deliveries,
                )
            else:
                payload = service.get_match_detail(event_id, refresh=refresh)
        except SportsProviderError as exc:
            return _provider_error_response(exc)

        return _no_cache(
            standard_response(
                data=payload,
                message=f'{self.sport_key.title()} match details retrieved successfully.',
            )
        )


class SportsEventListView(APIView):
    """
    GET /api/sports/events/
    Supports filters: sport, status, date, tournament.
    """

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_events'

    def get(self, request):
        sport = request.query_params.get('sport', 'all')
        status_filter = request.query_params.get('status', 'all')
        date_str = request.query_params.get('date', '')
        tournament = request.query_params.get('tournament', '')

        result = VideoStreamingService.list_events(
            sport=sport,
            status_filter=status_filter,
            date_str=date_str,
            tournament=tournament,
        )
        serialized = SportsEventSerializer(result['events'], many=True).data
        return _no_cache(
            standard_response(
                data={
                    'events': serialized,
                    'count': len(serialized),
                    'streamConfig': result['streamConfig'],
                },
                message='Sports events retrieved successfully.',
            )
        )


class SportsEventDetailView(APIView):
    """GET /api/sports/events/<event_id>/ — Single sports event metadata."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_events'

    def get(self, request, event_id: str):
        try:
            event = VideoStreamingService.get_event_detail(event_id)
        except VideoStreamingError as exc:
            return standard_response(
                success=False,
                message=exc.message,
                errors={'code': exc.code},
                status_code=exc.status_code,
            )

        return _no_cache(
            standard_response(
                data={'event': SportsEventSerializer(event).data},
                message='Sports event details retrieved successfully.',
            )
        )


class SportsEventStreamView(APIView):
    """
    GET /api/sports/events/<event_id>/stream/
    Requires authenticated JWT user and returns authorized Genius Sports Video-v3
    playback metadata without exposing private API credentials.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_stream'

    def get(self, request, event_id: str):
        region = str(request.query_params.get('region') or '').strip()
        device = str(request.query_params.get('device') or 'DESKTOP').strip()
        dma = str(request.query_params.get('dma') or '').strip()
        try:
            stream_payload = VideoStreamingService.get_authorized_stream(
                event_id=event_id,
                user=request.user,
                region=region,
                device=device,
                dma=dma,
            )
        except VideoStreamingError as exc:
            logger.info(
                'Stream request declined event=%s user=%s code=%s',
                event_id,
                request.user.id,
                exc.code,
            )
            return _no_cache(
                standard_response(
                    success=False,
                    message=exc.message,
                    errors={'code': exc.code},
                    status_code=exc.status_code,
                )
            )

        return _no_cache(
            standard_response(
                data=stream_payload,
                message='Authorized sports stream retrieved successfully.',
            )
        )


class SportsBetPlaceView(APIView):
    """
    POST /api/sports/bets/place/
    Places one or more sports bets (Back/Lay or Fancy) and debits coins
    atomically from the player's available wallet balance.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        raw = request.data
        if isinstance(raw, list):
            items = raw
        elif isinstance(raw, dict) and isinstance(raw.get('bets'), list):
            items = raw['bets']
        elif isinstance(raw, dict):
            items = [raw]
        else:
            items = []

        try:
            result = SportsBettingService.place_bets(request.user, items)
        except SportsBetError as exc:
            return _no_cache(
                standard_response(
                    success=False,
                    message=exc.message,
                    errors={'code': exc.code, **exc.details},
                    status_code=exc.status_code,
                )
            )

        return _no_cache(
            standard_response(
                data={
                    'bets': SportsBetSerializer(result['bets'], many=True).data,
                    'wallet': result['wallet'],
                },
                message=f"Placed {len(result['bets'])} sports bet(s) successfully.",
                status_code=201,
            )
        )


class SportsBetListView(APIView):
    """
    GET /api/sports/bets/
    Lists caller's sports bets; optionally checks vendor results when sync=1.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        sync = _is_truthy(request.query_params.get('sync', '1'))
        status_filter = request.query_params.get('status', 'all')
        result = SportsBettingService.list_user_bets(
            request.user,
            sync=sync,
            status_filter=status_filter,
        )
        return _no_cache(
            standard_response(
                data={
                    'bets': SportsBetSerializer(result['bets'], many=True).data,
                    'settledCount': result['settledCount'],
                    'wallet': result['wallet'],
                },
                message='Sports bets retrieved successfully.',
            )
        )


class SportsBetSettleView(APIView):
    """
    POST /api/sports/bets/settle/
    Checks Cricket Database / internal settlement status for caller's PENDING bets and
    credits winning coins (or refunds voided bets) atomically.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        result = SportsBettingService.sync_and_settle_user_bets(request.user, refresh=True)
        return _no_cache(
            standard_response(
                data={
                    'settledCount': result['settledCount'],
                    'settledBets': SportsBetSerializer(result['settledBets'], many=True).data,
                    'wallet': result['wallet'],
                },
                message='Sports bet results synchronized successfully.',
            )
        )


class SportsBetAdminSettleView(APIView):
    """
    POST /api/sports/admin/settle/
    Admin-only settlement override for declaring a market winner, fancy run, or void refund.
    """

    permission_classes = [IsAdminRole]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        market_id = str(data.get('marketId') or data.get('market_id') or '').strip()
        winner_id = str(data.get('winnerSelectionId') or data.get('winner_selection_id') or '').strip()
        is_refund = _is_truthy(data.get('isRefund') or data.get('is_refund'))
        raw_run = data.get('decisionRun') if data.get('decisionRun') is not None else data.get('decision_run')
        decision_run = None
        if raw_run not in (None, ''):
            try:
                decision_run = Decimal(str(raw_run))
            except (InvalidOperation, ValueError):
                return standard_response(
                    success=False,
                    message='Invalid decisionRun value.',
                    errors={'code': 'INVALID_INPUT'},
                    status_code=400,
                )

        try:
            res = SportsBettingService.admin_settle_market(
                market_id=market_id,
                winner_selection_id=winner_id,
                is_refund=is_refund,
                decision_run=decision_run,
            )
        except SportsBetError as exc:
            return standard_response(
                success=False,
                message=exc.message,
                errors={'code': exc.code},
                status_code=exc.status_code,
            )

        return _no_cache(
            standard_response(
                data={
                    'marketId': res['marketId'],
                    'settledCount': res['settledCount'],
                    'bets': SportsBetSerializer(res['bets'], many=True).data,
                },
                message=f"Settled {res['settledCount']} sports bet(s).",
            )
        )
