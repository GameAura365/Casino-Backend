"""
Redis Caching Layer for Teen Patti Active Rooms, Turns, Pot, and Sessions.
Falls back gracefully to in-memory cache if Redis is unavailable locally.
"""
import json
import logging
import sys
import time
from typing import Optional, Dict, Any
from django.conf import settings

logger = logging.getLogger(__name__)
_MEMORY_FALLBACK: Dict[str, str] = {}
_REDIS_DOWN_UNTIL: float = 0.0


def _get_redis_client():
    global _REDIS_DOWN_UNTIL
    if 'test' in sys.argv or time.monotonic() < _REDIS_DOWN_UNTIL:
        return None
    try:
        import redis
        host = getattr(settings, 'REDIS_HOST', '127.0.0.1')
        port = int(getattr(settings, 'REDIS_PORT', 6379))
        client = redis.Redis(host=host, port=port, db=1, socket_connect_timeout=0.2, socket_timeout=0.2)
        client.ping()
        return client
    except Exception:
        _REDIS_DOWN_UNTIL = time.monotonic() + 30.0
        return None


class TeenPattiRedisCache:
    """Caches real-time room, turn, and pot state in Redis with safe fallback."""

    @staticmethod
    def _key(prefix: str, identifier: str) -> str:
        return f"teenpatti:{prefix}:{identifier}"

    @classmethod
    def set_round_state(cls, round_code: str, state: Dict[str, Any], ttl: int = 3600) -> None:
        key = cls._key('round', round_code)
        payload = json.dumps(state, default=str)
        client = _get_redis_client()
        if client:
            try:
                client.setex(key, ttl, payload)
                return
            except Exception as exc:
                logger.debug("Redis set_round_state fallback: %s", exc)
        _MEMORY_FALLBACK[key] = payload

    @classmethod
    def get_round_state(cls, round_code: str) -> Optional[Dict[str, Any]]:
        key = cls._key('round', round_code)
        client = _get_redis_client()
        raw = None
        if client:
            try:
                val = client.get(key)
                if val:
                    raw = val.decode('utf-8') if isinstance(val, bytes) else val
            except Exception:
                pass
        if raw is None:
            raw = _MEMORY_FALLBACK.get(key)
        return json.loads(raw) if raw else None

    @classmethod
    def clear_round_state(cls, round_code: str) -> None:
        key = cls._key('round', round_code)
        _MEMORY_FALLBACK.pop(key, None)
        client = _get_redis_client()
        if client:
            try:
                client.delete(key)
            except Exception:
                pass
