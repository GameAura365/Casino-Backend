"""
Base APIView with uniform Rummy domain error handling.
"""
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.games.rummy.exceptions import RummyDomainError


class RummyBaseAPIView(APIView):
    """Provides consistent error serialization for all Rummy endpoints."""
    permission_classes = [IsAuthenticated]

    def handle_exception(self, exc):
        if isinstance(exc, RummyDomainError):
            payload = {
                'success': False,
                'error': {
                    'code': exc.code,
                    'message': exc.message,
                },
            }
            if exc.extra:
                payload['error'].update(exc.extra)
            return Response(payload, status=exc.http_status)
        return super().handle_exception(exc)

