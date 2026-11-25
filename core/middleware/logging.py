"""
Request Logging and Performance Middleware.
"""
import time
import logging

logger = logging.getLogger('core.request')


class RequestLoggingMiddleware:
    """Logs incoming request method, path, status, and duration."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start_time = time.time()
        response = self.get_response(request)
        duration_ms = (time.time() - start_time) * 1000

        # Do not log health check noise in production
        if request.path not in ('/api/health/', '/'):
            logger.debug(
                "%s %s %s (%.2f ms)",
                request.method,
                request.path,
                getattr(response, 'status_code', 200),
                duration_ms
            )

        return response

