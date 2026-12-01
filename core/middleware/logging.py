"""
Request Logging and Performance Middleware.
Logs every API request and response with game tags, masked payloads, status codes,
response summary, and execution duration in the backend console.
"""
import json
import logging
import time
from http import HTTPStatus

logger = logging.getLogger('core.request')

SENSITIVE_KEYS = {
    'password',
    'old_password',
    'new_password',
    'confirm_password',
    'token',
    'access',
    'refresh',
    'access_token',
    'refresh_token',
    'secret',
    'otp',
    'pin',
    'authorization',
}


def _mask_sensitive(data):
    """Recursively mask sensitive fields in dicts/lists."""
    if isinstance(data, dict):
        return {
            k: ('***MASKED***' if str(k).lower() in SENSITIVE_KEYS else _mask_sensitive(v))
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [_mask_sensitive(item) for item in data]
    return data


def _resolve_api_tag(path: str) -> str:
    p = (path or '').lower()
    if 'dragon-tiger' in p or 'dragontiger' in p:
        return '[DRAGON TIGER API]'
    if 'andhra-bhar' in p or 'andar-bahar' in p or p.startswith('/api/game/'):
        if any(seg in p for seg in ('start', 'draw-card', 'discard-card', 'declare', 'drop', 'status', 'result')) and 'andhra' not in p:
            if any(p.startswith(prefix) for prefix in (
                '/api/game/start', '/api/game/draw-card', '/api/game/discard-card',
                '/api/game/declare', '/api/game/drop', '/api/game/status', '/api/game/result',
            )):
                return '[RUMMY API]'
        return '[ANDAR BAHAR API]'
    if 'lucky-7' in p or 'lucky7' in p:
        return '[LUCKY 7 API]'
    if 'teenpatti' in p or 'teen-patti' in p:
        return '[TEEN PATTI API]'
    if 'rummy' in p:
        return '[RUMMY API]'
    if '/api/admin/' in p:
        return '[ADMIN API]'
    if '/api/wallet' in p or '/api/transactions' in p:
        return '[WALLET API]'
    return '[API]'


def _status_label(code: int) -> str:
    try:
        phrase = HTTPStatus(code).phrase.upper()
        return f"{code} {phrase}"
    except ValueError:
        return str(code)


class RequestLoggingMiddleware:
    """Logs incoming API method, path, masked payload, status code, response, and duration."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path in ('/api/health/', '/') or not request.path.startswith('/api/'):
            return self.get_response(request)

        start_time = time.time()
        payload_str = ''
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            try:
                raw_body = request.body.decode('utf-8') if request.body else ''
                if raw_body:
                    parsed = json.loads(raw_body)
                    payload_str = json.dumps(_mask_sensitive(parsed), ensure_ascii=False)[:400]
            except Exception:
                payload_str = '<non-json body>'

        response = self.get_response(request)
        duration_ms = (time.time() - start_time) * 1000

        # Prevent browser/proxy 304 Not Modified caching on live API responses
        if hasattr(response, '__setitem__'):
            response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response['Pragma'] = 'no-cache'
            response['Expires'] = '0'
            for hdr in ('ETag', 'Last-Modified'):
                if hdr in response:
                    del response[hdr]

        status_code = getattr(response, 'status_code', 200)
        tag = _resolve_api_tag(request.path)

        resp_summary = ''
        resp_message = ''
        try:
            content_type = response.get('Content-Type', '') if hasattr(response, 'get') else ''
            if 'application/json' in content_type and hasattr(response, 'content') and response.content:
                resp_json = json.loads(response.content.decode('utf-8'))
                if isinstance(resp_json, dict) and resp_json.get('message'):
                    resp_message = str(resp_json.get('message'))
                resp_summary = json.dumps(_mask_sensitive(resp_json), ensure_ascii=False)[:500]
        except Exception:
            resp_summary = ''

        log_lines = [
            f"{tag}",
            f"Method: {request.method}",
            f"Endpoint: {request.path}",
            f"Status: {_status_label(status_code)} ({duration_ms:.2f} ms)",
        ]
        if resp_message:
            log_lines.append(f"Message: {resp_message}")
        if payload_str:
            log_lines.append(f"Payload: {payload_str}")
        if resp_summary:
            log_lines.append(f"Response: {resp_summary}")

        log_msg = "\n".join(log_lines)
        if status_code >= 500:
            logger.error(log_msg)
        elif status_code >= 400:
            logger.warning(log_msg)
        else:
            logger.info(log_msg)

        return response
