"""REST API Views for Sportradar Cricket Data & Team-Side / Ball-by-Ball Bets."""
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdminOrManagerRole
from core.utils import standard_response

from .bet_services import CricketBetError, CricketBetService
from .client import CricketApiError
from .constants import DEFAULT_MATCH_LIMIT
from .services import CricketDataService


def _parse_int_param(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _parse_bool_param(value) -> bool:
    return str(value or '').strip().lower() in ('1', 'true', 'yes')


def _no_cache(response):
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response['Pragma'] = 'no-cache'
    return response


class CricketMatchesView(APIView):
    """GET /api/cricket/matches/ — Live & upcoming cricket matches + BinaryMarkets."""
    permission_classes = [AllowAny]

    def get(self, request):
        status_filter = request.query_params.get('status', 'all')
        limit = _parse_int_param(request.query_params.get('limit'), DEFAULT_MATCH_LIMIT)
        force_refresh = _parse_bool_param(request.query_params.get('refresh'))
        try:
            payload = CricketDataService.get_matches_feed(
                status_filter=status_filter,
                limit=limit,
                force_refresh=force_refresh,
            )
        except CricketApiError as exc:
            return standard_response(
                success=False,
                message=exc.message,
                status_code=exc.status_code,
            )
        return _no_cache(standard_response(
            data={
                'matches': payload['matches'],
                'binaryMarkets': payload['binaryMarkets'],
                'counts': payload['counts'],
                'fromCache': payload['fromCache'],
                'fetchedAt': payload['fetchedAt'],
            },
            message='Cricket matches retrieved successfully.',
        ))


class CricketScoresView(APIView):
    """GET /api/cricket/scores/ — Live cricket scores & fixtures."""
    permission_classes = [AllowAny]

    def get(self, request):
        limit = _parse_int_param(request.query_params.get('limit'), DEFAULT_MATCH_LIMIT)
        force_refresh = _parse_bool_param(request.query_params.get('refresh'))
        try:
            payload = CricketDataService.get_scores_feed(
                limit=limit,
                force_refresh=force_refresh,
            )
        except CricketApiError as exc:
            return standard_response(
                success=False,
                message=exc.message,
                status_code=exc.status_code,
            )
        return _no_cache(standard_response(
            data={
                'scores': payload['scores'],
                'binaryMarkets': payload['binaryMarkets'],
                'fromCache': payload['fromCache'],
                'fetchedAt': payload['fetchedAt'],
            },
            message='Cricket scores retrieved successfully.',
        ))


class CricketMatchDetailView(APIView):
    """GET /api/cricket/matches/<match_id>/ — Match scorecard + ball-by-ball timeline."""
    permission_classes = [AllowAny]

    def get(self, request, match_id: str):
        force_refresh = _parse_bool_param(request.query_params.get('refresh'))
        try:
            payload = CricketDataService.get_match_detail(
                match_id=match_id,
                force_refresh=force_refresh,
            )
        except CricketApiError as exc:
            return standard_response(
                success=False,
                message=exc.message,
                status_code=exc.status_code,
            )
        return _no_cache(standard_response(
            data=payload,
            message='Cricket match detail retrieved successfully.',
        ))


class CricketBetPlaceView(APIView):
    """POST /api/cricket/bets/place/ — Place a Team-Side or Ball-by-Ball coin bet."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            result = CricketBetService.place_bet(request.user, request.data or {})
        except CricketBetError as exc:
            return standard_response(
                success=False,
                message=exc.message,
                status_code=exc.status_code,
            )
        return standard_response(
            data=result,
            message='Cricket bet placed successfully.',
            status_code=status.HTTP_201_CREATED,
        )


class CricketBetListView(APIView):
    """GET /api/cricket/bets/ — List authenticated user's cricket bets."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        match_id = str(request.query_params.get('match_id') or '').strip()
        limit = _parse_int_param(request.query_params.get('limit'), 50)
        bets = CricketBetService.list_user_bets(request.user, match_id=match_id, limit=limit)
        return standard_response(
            data={'bets': bets},
            message='Cricket bets retrieved successfully.',
        )


class AdminCricketMatchesView(APIView):
    """GET /api/cricket/admin/matches/ — Normalized Cricket events for Admin Panel."""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        status_filter = request.query_params.get('status', 'all')
        limit = _parse_int_param(request.query_params.get('limit'), DEFAULT_MATCH_LIMIT)
        force_refresh = _parse_bool_param(request.query_params.get('refresh'))
        try:
            payload = CricketDataService.get_admin_events(
                status_filter=status_filter,
                limit=limit,
                force_refresh=force_refresh,
            )
        except CricketApiError as exc:
            return standard_response(
                success=False,
                message=exc.message,
                status_code=exc.status_code,
            )
        return _no_cache(standard_response(
            data={
                'events': payload['events'],
                'matches': payload['matches'],
                'counts': payload['counts'],
                'fromCache': payload['fromCache'],
                'fetchedAt': payload['fetchedAt'],
            },
            message='Admin cricket events retrieved successfully.',
        ))
