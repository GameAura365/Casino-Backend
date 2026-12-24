"""
REST API Views for:
1. Betfair Vendor API (`https://vendorapi.tresting.com/v3/` — all 12 documented endpoints)
2. Sports Bet Placement & Settlement (/api/sports/bets/*)
3. TVScore Live Video Streaming (/api/sports/events/*)
"""
from decimal import Decimal, InvalidOperation
import logging

from django.core.cache import cache
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdminRole
from core.utils import standard_response

from .serializers import SportsBetSerializer, SportsEventSerializer
from .services import (
    BetfairSportsService,
    BetfairVendorClient,
    BetfairVendorError,
    SportsBetError,
    SportsBettingService,
    VideoStreamingError,
    VideoStreamingService,
)
from .services.betfair_sports_service import (
    get_visibility_version,
    set_match_visibility,
)

logger = logging.getLogger('apps.sports')

BETFAIR_SUPPORTED_SPORTS = {'cricket', 'football', 'tennis', 'horse-racing', 'greyhound'}
# Short server-side cache for fully assembled board payloads. HTTP responses stay
# no-store so browsers never hold stale odds, while concurrent viewers / quick
# re-requests avoid recomputing the same upstream fan-out.
SPORTS_VIEW_CACHE_SECONDS = 10


def _cached_sports_payload(cache_key: str, refresh: bool, producer):
    if not refresh:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
    payload = producer()
    cache.set(cache_key, payload, timeout=SPORTS_VIEW_CACHE_SECONDS)
    return payload


def _no_cache(response):
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response['Pragma'] = 'no-cache'
    return response


def _is_truthy(raw_val) -> bool:
    return str(raw_val or '').strip().lower() in ('1', 'true', 'yes', 'on')


def _provider_error_response(exc):
    return _no_cache(
        standard_response(
            success=False,
            message=exc.message,
            errors={'code': exc.code, **exc.details},
            status_code=exc.status_code,
        )
    )


def _split_csv_param(raw_val: str) -> list[str]:
    return [part.strip() for part in str(raw_val or '').split(',') if part.strip()]


class SportsProvidersStatusView(APIView):
    """GET /api/sports/providers/status/ — Health & configuration overview without exposing secrets."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_events'

    def get(self, request):
        betfair_enabled = BetfairSportsService.is_configured()
        betfair_sports = []
        betfair_error = None
        if betfair_enabled:
            try:
                betfair_sports = BetfairVendorClient.get_event_list(
                    refresh=_is_truthy(request.query_params.get('refresh'))
                )
            except BetfairVendorError as exc:
                betfair_error = exc.message

        def _sport_entry(sport_key: str, default_name: str, is_racing: bool = False):
            return {
                'sport': sport_key,
                'providerName': 'Betfair Vendor API' if betfair_enabled else 'Unconfigured',
                'configured': betfair_enabled,
                'available': betfair_enabled and betfair_error is None,
                'isRacing': is_racing,
                'notice': betfair_error if betfair_enabled else f'{default_name} provider disabled.',
            }

        return _no_cache(
            standard_response(
                data={
                    'providers': [
                        _sport_entry('cricket', 'Cricket'),
                        _sport_entry('football', 'Football'),
                        _sport_entry('tennis', 'Tennis'),
                        _sport_entry('horse-racing', 'Horse Racing', is_racing=True),
                        _sport_entry('greyhound', 'Greyhound Racing', is_racing=True),
                    ],
                    'betfairVendor': {
                        'enabled': betfair_enabled,
                        'baseUrl': BetfairVendorClient.get_config()['base_url'],
                        'available': betfair_enabled and betfair_error is None,
                        'eventListCount': len(betfair_sports),
                        'notice': betfair_error,
                    },
                    'videoStreaming': VideoStreamingService.get_stream_config(),
                },
                message='Sports provider status retrieved successfully.',
            )
        )


class SportMatchListView(APIView):
    """
    GET /api/sports/<sport>/
    Supports Cricket, Football, Tennis, Horse Racing (sportId=7), and Greyhound (sportId=4339).
    """

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_events'
    sport_key = 'cricket'

    def get(self, request):
        if self.sport_key not in BETFAIR_SUPPORTED_SPORTS:
            return standard_response(
                success=False,
                message=f"Unsupported sport '{self.sport_key}'.",
                status_code=404,
            )

        competition_id = str(request.query_params.get('competition_id') or '').strip()
        tournament = str(request.query_params.get('tournament') or '').strip()
        status_filter = str(request.query_params.get('status') or 'all').strip()
        tier_filter = str(request.query_params.get('tier') or 'all').strip()
        refresh = _is_truthy(request.query_params.get('refresh'))

        vis_version = get_visibility_version()
        cache_key = (
            f'sports:view:matches:{self.sport_key}:v{vis_version}:{competition_id}:'
            f'{tournament}:{status_filter}:{tier_filter}'
        )
        try:
            payload = _cached_sports_payload(
                cache_key,
                refresh,
                lambda: BetfairSportsService.get_matches(
                    self.sport_key,
                    competition_id=competition_id,
                    tournament=tournament,
                    status_filter=status_filter,
                    tier_filter=tier_filter,
                    refresh=refresh,
                ),
            )
        except BetfairVendorError as exc:
            return _provider_error_response(exc)

        return _no_cache(
            standard_response(
                data=payload,
                message=f'{self.sport_key.replace("-", " ").title()} matches retrieved successfully.',
            )
        )


class SportMatchDetailView(APIView):
    """GET /api/sports/<sport>/<event_id>/ — Retrieves normalized Betfair markets, odds, and bookmaker/fancy."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_events'
    sport_key = 'cricket'

    def get(self, request, event_id: str):
        if self.sport_key not in BETFAIR_SUPPORTED_SPORTS:
            return standard_response(
                success=False,
                message=f"Unsupported sport '{self.sport_key}'.",
                status_code=404,
            )

        vis_version = get_visibility_version()
        refresh = _is_truthy(request.query_params.get('refresh'))
        cache_key = f'sports:view:detail:{self.sport_key}:v{vis_version}:{event_id}'
        try:
            payload = _cached_sports_payload(
                cache_key,
                refresh,
                lambda: BetfairSportsService.get_match_detail(
                    self.sport_key,
                    event_id,
                    refresh=refresh,
                ),
            )
        except BetfairVendorError as exc:
            return _provider_error_response(exc)

        return _no_cache(
            standard_response(
                data=payload,
                message=f'{self.sport_key.replace("-", " ").title()} match details retrieved successfully.',
            )
        )


class BetfairVendorProxyView(APIView):
    """
    Direct backend proxy endpoints covering all 12 documented Betfair Vendor APIs:
    eventList, seriesList, matchList, marketList, betfairOdds, bookmakerFancy,
    betfairResults, fancyResult, racingSeriesList, racingMatchList, racingMarketList,
    and betfairRacingOdds.
    """

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_events'
    endpoint_key = 'eventList'

    def get(self, request):
        refresh = _is_truthy(request.query_params.get('refresh'))
        qp = request.query_params

        def _require(name: str, default: str = '') -> str:
            val = str(qp.get(name) or default).strip()
            if not val:
                raise BetfairVendorError(
                    f"Query parameter '{name}' is required.",
                    code='MISSING_PARAM',
                    status_code=400,
                )
            return val

        try:
            key = self.endpoint_key
            if key == 'eventList':
                data = {'sports': BetfairVendorClient.get_event_list(refresh=refresh)}
            elif key == 'seriesList':
                sport_id = _require('sportId', str(qp.get('sport_id') or ''))
                data = {'series': BetfairVendorClient.get_series_list(sport_id, refresh=refresh)}
            elif key == 'matchList':
                sport_id = _require('sportId', str(qp.get('sport_id') or ''))
                comp_id = _require('competitionId', str(qp.get('competition_id') or ''))
                data = {'matches': BetfairVendorClient.get_match_list(sport_id, comp_id, refresh=refresh)}
            elif key == 'marketList':
                event_id = _require('eventId', str(qp.get('event_id') or ''))
                data = {'markets': BetfairVendorClient.get_market_list(event_id, refresh=refresh)}
            elif key == 'betfairOdds':
                ids = _split_csv_param(qp.get('marketIds') or qp.get('market_ids') or qp.get('marketId') or '')
                if not ids:
                    raise BetfairVendorError("Query parameter 'marketIds' is required.", code='MISSING_PARAM', status_code=400)
                data = {'odds': BetfairVendorClient.get_betfair_odds(ids, refresh=refresh)}
            elif key == 'bookmakerFancy':
                event_id = _require('eventId', str(qp.get('event_id') or ''))
                data = BetfairVendorClient.get_bookmaker_fancy(event_id, refresh=refresh)
            elif key == 'betfairResults':
                ids = _split_csv_param(qp.get('marketIds') or qp.get('market_ids') or qp.get('marketId') or '')
                if not ids:
                    raise BetfairVendorError("Query parameter 'marketIds' is required.", code='MISSING_PARAM', status_code=400)
                data = {'results': BetfairVendorClient.get_betfair_results(ids, refresh=refresh)}
            elif key == 'fancyResult':
                event_id = _require('eventId', str(qp.get('eventid') or qp.get('event_id') or ''))
                data = {'fancyResults': BetfairVendorClient.get_fancy_result(event_id, refresh=refresh)}
            elif key == 'racingSeriesList':
                sport_id = _require('sportId', str(qp.get('sport_id') or '7'))
                data = {'series': BetfairVendorClient.get_racing_series_list(sport_id, refresh=refresh)}
            elif key == 'racingMatchList':
                sport_id = _require('sportId', str(qp.get('sport_id') or '7'))
                comp_id = _require('competitionId', str(qp.get('competition_id') or ''))
                data = {'matches': BetfairVendorClient.get_racing_match_list(sport_id, comp_id, refresh=refresh)}
            elif key == 'racingMarketList':
                event_id = _require('eventId', str(qp.get('event_id') or ''))
                data = {'markets': BetfairVendorClient.get_racing_market_list(event_id, refresh=refresh)}
            elif key == 'betfairRacingOdds':
                market_id = _require('marketId', str(qp.get('market_id') or qp.get('marketIds') or ''))
                data = {'odds': BetfairVendorClient.get_betfair_racing_odds(market_id, refresh=refresh)}
            else:
                raise BetfairVendorError(f"Unsupported vendor endpoint '{key}'.", code='INVALID_ENDPOINT', status_code=404)
        except BetfairVendorError as exc:
            return _provider_error_response(exc)

        return _no_cache(
            standard_response(
                data=data,
                message=f'Vendor {self.endpoint_key} retrieved successfully.',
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
    Requires authenticated JWT user and returns stream status or configured
    authorized stream payload without exposing private credentials.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_stream'

    def get(self, request, event_id: str):
        region = str(request.query_params.get('region') or '').strip()
        device = str(request.query_params.get('device') or 'DESKTOP').strip()
        dma = str(request.query_params.get('dma') or '').strip()
        sport = str(request.query_params.get('sport') or '').strip()
        event_name = str(request.query_params.get('event_name') or request.query_params.get('eventName') or '').strip()
        tournament = str(request.query_params.get('tournament') or '').strip()
        try:
            stream_payload = VideoStreamingService.get_authorized_stream(
                event_id=event_id,
                user=request.user,
                region=region,
                device=device,
                dma=dma,
                sport=sport,
                event_name=event_name,
                tournament=tournament,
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


class AdminSportsMatchesView(APIView):
    """
    GET /api/sports/admin/matches/?sport=cricket&status=live
    GET /api/sports/admin/matches/<sport_key>/
    Admin endpoint returning all matches (including disabled ones) with `isEnabled` flag
    for Cricket, Tennis, and Football toggles.
    """

    permission_classes = [IsAdminRole]

    def get(self, request, sport_key: str = ''):
        resolved_sport = str(sport_key or request.query_params.get('sport') or 'cricket').strip().lower()
        if resolved_sport == 'soccer':
            resolved_sport = 'football'
        if resolved_sport not in BETFAIR_SUPPORTED_SPORTS:
            return standard_response(
                success=False,
                message=f"Unsupported sport '{resolved_sport}'.",
                status_code=404,
            )

        status_filter = str(request.query_params.get('status') or 'live').strip().lower()
        refresh = _is_truthy(request.query_params.get('refresh'))
        try:
            payload = BetfairSportsService.get_matches(
                resolved_sport,
                status_filter=status_filter,
                refresh=refresh,
                include_disabled=True,
            )
        except BetfairVendorError as exc:
            return _provider_error_response(exc)

        matches = payload.get('matches') or []
        disabled_count = sum(1 for m in matches if m.get('isEnabled') is False)
        return _no_cache(
            standard_response(
                data={
                    **payload,
                    'statusFilter': status_filter,
                    'totalCount': len(matches),
                    'enabledCount': len(matches) - disabled_count,
                    'disabledCount': disabled_count,
                },
                message=f'Admin {resolved_sport.replace("-", " ").title()} matches retrieved successfully.',
            )
        )


class AdminSportsMatchVisibilityView(APIView):
    """
    POST / PATCH /api/sports/admin/matches/<event_id>/visibility/
    Allows Admin to disable or enable a match on the User Panel (default enabled).
    """

    permission_classes = [IsAdminRole]

    def _update_visibility(self, request, event_id: str):
        clean_id = str(event_id or '').strip()
        if not clean_id:
            return standard_response(
                success=False,
                message='Invalid eventId.',
                errors={'code': 'INVALID_EVENT_ID'},
                status_code=400,
            )

        body = request.data if isinstance(request.data, dict) else {}
        if 'isEnabled' not in body and 'is_enabled' not in body:
            return standard_response(
                success=False,
                message="Field 'isEnabled' (boolean) is required.",
                errors={'code': 'MISSING_FIELDS'},
                status_code=400,
            )

        raw_enabled = body['isEnabled'] if 'isEnabled' in body else body['is_enabled']
        if isinstance(raw_enabled, bool):
            is_enabled = raw_enabled
        else:
            is_enabled = _is_truthy(raw_enabled)

        sport_key = str(body.get('sport') or 'cricket').strip().lower().replace('_', '-')
        if sport_key == 'soccer':
            sport_key = 'football'
        if sport_key not in BETFAIR_SUPPORTED_SPORTS:
            return standard_response(
                success=False,
                message=f"Unsupported sport '{sport_key}'.",
                errors={'code': 'INVALID_SPORT'},
                status_code=400,
            )

        match_name = str(body.get('matchName') or body.get('match_name') or '').strip()
        result = set_match_visibility(
            clean_id,
            sport_key=sport_key,
            is_enabled=is_enabled,
            match_name=match_name,
            actor=request.user,
        )
        action_label = 'enabled' if result['isEnabled'] else 'disabled'
        return _no_cache(
            standard_response(
                data=result,
                message=f"Match {result['eventId']} {action_label} successfully.",
            )
        )

    def post(self, request, event_id: str):
        return self._update_visibility(request, event_id)

    def patch(self, request, event_id: str):
        return self._update_visibility(request, event_id)
