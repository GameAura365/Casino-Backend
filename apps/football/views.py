"""REST API Views for Live Football Data (User & Admin portals)."""
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdminOrManagerRole
from core.utils import standard_response

from .client import FootballApiError
from .constants import DEFAULT_MATCH_LIMIT
from .services import FootballDataService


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


class FootballMatchesView(APIView):
    """GET /api/football/matches/ — Live & today's football fixtures + BinaryMarkets."""
    permission_classes = [AllowAny]

    def get(self, request):
        status_filter = request.query_params.get('status', 'all')
        limit = _parse_int_param(request.query_params.get('limit'), DEFAULT_MATCH_LIMIT)
        force_refresh = _parse_bool_param(request.query_params.get('refresh'))
        try:
            payload = FootballDataService.get_matches_feed(
                status_filter=status_filter,
                limit=limit,
                force_refresh=force_refresh,
            )
        except FootballApiError as exc:
            return standard_response(
                success=False,
                message=exc.message,
                status_code=exc.status_code,
            )
        return _no_cache(standard_response(
            data=payload,
            message='Football matches retrieved successfully.',
        ))


class FootballMatchDetailView(APIView):
    """GET /api/football/matches/<fixture_id>/ — Single football fixture detail."""
    permission_classes = [AllowAny]

    def get(self, request, match_id: str):
        force_refresh = _parse_bool_param(request.query_params.get('refresh'))
        try:
            payload = FootballDataService.get_match_detail(
                match_id=match_id,
                force_refresh=force_refresh,
            )
        except FootballApiError as exc:
            return standard_response(
                success=False,
                message=exc.message,
                status_code=exc.status_code,
            )
        return _no_cache(standard_response(
            data=payload,
            message='Football match detail retrieved successfully.',
        ))


class AdminFootballMatchesView(APIView):
    """GET /api/football/admin/matches/ — Normalized Football events for Admin Panel."""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        status_filter = request.query_params.get('status', 'all')
        limit = _parse_int_param(request.query_params.get('limit'), DEFAULT_MATCH_LIMIT)
        force_refresh = _parse_bool_param(request.query_params.get('refresh'))
        try:
            payload = FootballDataService.get_admin_events(
                status_filter=status_filter,
                limit=limit,
                force_refresh=force_refresh,
            )
        except FootballApiError as exc:
            return standard_response(
                success=False,
                message=exc.message,
                status_code=exc.status_code,
            )
        return _no_cache(standard_response(
            data=payload,
            message='Admin football events retrieved successfully.',
            status_code=status.HTTP_200_OK,
        ))

