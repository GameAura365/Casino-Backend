"""REST API Views for Live Sports Events and Authorized Sportradar AV Streaming."""
import logging

from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from core.utils import standard_response

from .serializers import SportsEventSerializer
from .services import SportradarError, SportradarService

logger = logging.getLogger(__name__)


def _no_cache(response):
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response['Pragma'] = 'no-cache'
    return response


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

        result = SportradarService.list_events(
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
                    'avIntegration': result['avIntegration'],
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
            event = SportradarService.get_event_detail(event_id)
        except SportradarError as exc:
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
    Requires authenticated JWT user and returns authorized Sportradar AV player
    initialization data without exposing private AV API Bearer credentials.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'sports_stream'

    def get(self, request, event_id: str):
        try:
            stream_payload = SportradarService.get_authorized_stream(
                event_id=event_id,
                user=request.user,
            )
        except SportradarError as exc:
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

