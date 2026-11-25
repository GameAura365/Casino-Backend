"""
Database Resilience Middleware.
Catches transient database connection errors (such as MySQL error 1226: max_connections_per_hour exceeded)
and returns a clean, structured JSON response instead of an uncaught 500 crash.
"""
import logging
from django.db.utils import OperationalError
from django.http import JsonResponse

logger = logging.getLogger(__name__)


class DatabaseResilienceMiddleware:
    """Catches database connection exhaustion and operational errors gracefully."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if isinstance(exception, OperationalError):
            err_msg = str(exception)
            if "1226" in err_msg or "max_connections_per_hour" in err_msg:
                logger.error("[DatabaseResilience] Remote MySQL hourly connection limit reached: %s", err_msg)
                return JsonResponse({
                    "success": False,
                    "message": "Database connection quota temporarily congested. Please retry in a moment.",
                    "error_code": "DB_QUOTA_EXCEEDED",
                    "data": None
                }, status=503, headers={"Retry-After": "60"})
            elif "Can't connect to MySQL server" in err_msg or "Lost connection to MySQL" in err_msg:
                logger.error("[DatabaseResilience] MySQL connection drop: %s", err_msg)
                return JsonResponse({
                    "success": False,
                    "message": "Database connection temporarily interrupted. Retrying...",
                    "error_code": "DB_CONNECTION_LOST",
                    "data": None
                }, status=503, headers={"Retry-After": "10"})
        return None

