"""
Redis State, Distributed Locking, and Turn Timer Storage Service.
Uses Redis when available, with a thread-safe in-memory fallback for local dev/tests.
"""
import json
import threading
import time
from typing import Any, Dict, Optional, Tuple
from django.conf import settings


class _InMemoryStore:
    """Thread-safe fallback store when Redis server is not running locally."""

    def __init__(self):
        self._lock = threading.Lock()
        self._data: Dict[str, Tuple[str, Optional[float]]] = {}

    def get(self, key: str) -> Optional[str]:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            val, exp = entry
            if exp is not None and time.time() > exp:
                del self._data[key]
                return None
            return val

    def set(self, key: str, value: str, ex: Optional[int] = None, nx: bool = False) -> bool:
        with self._lock:
            existing = self.get_unlocked(key)
            if nx and existing is not None:
                return False
            exp = (time.time() + ex) if ex else None
            self._data[key] = (value, exp)
            return True

    def get_unlocked(self, key: str) -> Optional[str]:
        entry = self._data.get(key)
        if entry is None:
            return None
        val, exp = entry
        if exp is not None and time.time() > exp:
            del self._data[key]
            return None
        return val

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)


_MEM_STORE = _InMemoryStore()


class RummyRedisService:
    """Manages cached game state, turn countdown metadata, and distributed locks in Redis."""

    _client = None
    _client_checked_at = 0.0

    @classmethod
    def _get_client(cls):
        now = time.time()
        if cls._client is not None:
            return cls._client
        if now - cls._client_checked_at < 10.0:
            return None
        cls._client_checked_at = now
        try:
            import redis
            client = redis.Redis(
                host=getattr(settings, 'REDIS_HOST', '127.0.0.1'),
                port=int(getattr(settings, 'REDIS_PORT', 6379)),
                decode_responses=True,
                socket_connect_timeout=0.3,
                socket_timeout=0.5,
            )
            client.ping()
            cls._client = client
            return cls._client
        except Exception:
            return None

    @classmethod
    def set_json(cls, key: str, payload: Dict[str, Any], ttl_seconds: int = 3600) -> None:
        raw = json.dumps(payload, default=str)
        client = cls._get_client()
        if client is not None:
            try:
                client.set(key, raw, ex=ttl_seconds)
                return
            except Exception:
                pass
        _MEM_STORE.set(key, raw, ex=ttl_seconds)

    @classmethod
    def get_json(cls, key: str) -> Optional[Dict[str, Any]]:
        client = cls._get_client()
        raw = None
        if client is not None:
            try:
                raw = client.get(key)
            except Exception:
                raw = None
        if raw is None:
            raw = _MEM_STORE.get(key)
        if not raw:
            return None
        try:
            return json.loads(raw)
        except Exception:
            return None

    @classmethod
    def delete_key(cls, key: str) -> None:
        client = cls._get_client()
        if client is not None:
            try:
                client.delete(key)
            except Exception:
                pass
        _MEM_STORE.delete(key)

    @classmethod
    def cache_game_state(cls, game_id: str, state: Dict[str, Any]) -> None:
        cls.set_json(f"rummy:game:{game_id}:state", state, ttl_seconds=7200)

    @classmethod
    def get_cached_game_state(cls, game_id: str) -> Optional[Dict[str, Any]]:
        return cls.get_json(f"rummy:game:{game_id}:state")

    @classmethod
    def set_turn_timer(cls, game_id: str, user_id: int, duration_seconds: int) -> Dict[str, Any]:
        now = time.time()
        payload = {
            'game_id': str(game_id),
            'user_id': user_id,
            'duration': duration_seconds,
            'started_at': now,
            'expires_at': now + duration_seconds,
            'active': True,
        }
        cls.set_json(f"rummy:game:{game_id}:timer", payload, ttl_seconds=duration_seconds + 60)
        return payload

    @classmethod
    def get_remaining_seconds(cls, game_id: str) -> int:
        timer = cls.get_json(f"rummy:game:{game_id}:timer")
        if not timer or not timer.get('active'):
            return 0
        rem = int(round(timer['expires_at'] - time.time()))
        return max(0, rem)

    @classmethod
    def stop_timer(cls, game_id: str) -> None:
        cls.delete_key(f"rummy:game:{game_id}:timer")
