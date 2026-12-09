"""
Process-wide thread-safe MySQL connection pool for PyMySQL + Django ORM.

Prevents per-thread connection proliferation and Hostinger `max_connections_per_hour`
exhaustion by reusing a bounded pool of persistent PyMySQL connections across all
request threads, ASGI workers, and background tasks.
"""
import atexit
import logging
import os
import queue
import threading
import time
from typing import Any, Optional, Tuple

import pymysql

logger = logging.getLogger('core.database')

_RAW_CONNECT = pymysql.connect
_POOL_LOCK = threading.Lock()
_POOL: Optional[queue.Queue] = None
_ACTIVE_COUNT = 0
_POOL_CONFIG_KEY: Optional[Tuple[Any, ...]] = None
_INSTALLED = False


def _get_pool_limits() -> Tuple[int, int, float]:
    pool_size = max(1, int(os.getenv('DB_POOL_SIZE', '5')))
    max_overflow = max(0, int(os.getenv('DB_MAX_OVERFLOW', '5')))
    pool_timeout = max(1.0, float(os.getenv('DB_POOL_TIMEOUT', '10')))
    return pool_size, max_overflow, pool_timeout


def _safe_close_raw(conn: Any) -> None:
    try:
        if conn is not None and getattr(conn, 'open', False):
            conn.close()
    except Exception:
        pass


class _PooledConnectionProxy:
    """Proxies a PyMySQL connection and returns it to the pool on close()."""

    def __init__(self, raw_conn: Any, pool_ref: queue.Queue):
        object.__setattr__(self, '_conn', raw_conn)
        object.__setattr__(self, '_pool', pool_ref)
        object.__setattr__(self, '_closed', False)

    def close(self) -> None:
        if object.__getattribute__(self, '_closed'):
            return
        object.__setattr__(self, '_closed', True)
        raw_conn = object.__getattribute__(self, '_conn')
        pool_ref = object.__getattribute__(self, '_pool')
        _release_connection(raw_conn, pool_ref)

    def __getattr__(self, name: str) -> Any:
        raw_conn = object.__getattribute__(self, '_conn')
        return getattr(raw_conn, name)

    def __setattr__(self, name: str, value: Any) -> None:
        raw_conn = object.__getattribute__(self, '_conn')
        setattr(raw_conn, name, value)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False


def _release_connection(raw_conn: Any, pool_ref: queue.Queue) -> None:
    global _ACTIVE_COUNT
    if raw_conn is None or not getattr(raw_conn, 'open', False):
        _safe_close_raw(raw_conn)
        with _POOL_LOCK:
            _ACTIVE_COUNT = max(0, _ACTIVE_COUNT - 1)
        return

    try:
        # Ensure no uncommitted transaction state leaks to the next borrower.
        if not raw_conn.get_autocommit():
            raw_conn.rollback()
        raw_conn.autocommit(True)
    except Exception:
        _safe_close_raw(raw_conn)
        with _POOL_LOCK:
            _ACTIVE_COUNT = max(0, _ACTIVE_COUNT - 1)
        return

    try:
        pool_ref.put_nowait((raw_conn, time.monotonic()))
    except queue.Full:
        # Overflow connection: close it instead of exceeding pool_size.
        _safe_close_raw(raw_conn)
        with _POOL_LOCK:
            _ACTIVE_COUNT = max(0, _ACTIVE_COUNT - 1)


def _is_conn_healthy(raw_conn: Any) -> bool:
    if raw_conn is None or not getattr(raw_conn, 'open', False):
        return False
    try:
        raw_conn.ping(reconnect=False)
        return True
    except Exception:
        return False


def pooled_connect(*args, **kwargs) -> Any:
    """
    Drop-in replacement for pymysql.connect() backed by a process-wide QueuePool.
    """
    global _POOL, _ACTIVE_COUNT, _POOL_CONFIG_KEY

    # Allow bypassing pool for explicit one-off probes if requested.
    if kwargs.pop('_bypass_pool', False):
        return _RAW_CONNECT(*args, **kwargs)

    pool_size, max_overflow, pool_timeout = _get_pool_limits()
    max_total = pool_size + max_overflow
    config_key = (
        kwargs.get('host'),
        kwargs.get('port'),
        kwargs.get('user'),
        kwargs.get('database') or kwargs.get('db'),
    )

    with _POOL_LOCK:
        if _POOL is None or _POOL_CONFIG_KEY != config_key:
            if _POOL is not None:
                while not _POOL.empty():
                    try:
                        old_conn, _ = _POOL.get_nowait()
                        _safe_close_raw(old_conn)
                    except queue.Empty:
                        break
            _POOL = queue.Queue(maxsize=pool_size)
            _ACTIVE_COUNT = 0
            _POOL_CONFIG_KEY = config_key
        pool_ref = _POOL

    # 1. Try to reuse an existing idle connection from the pool.
    while True:
        try:
            raw_conn, _ = pool_ref.get_nowait()
        except queue.Empty:
            break

        if _is_conn_healthy(raw_conn):
            return _PooledConnectionProxy(raw_conn, pool_ref)

        # Stale/broken connection: discard and decrement active count.
        _safe_close_raw(raw_conn)
        with _POOL_LOCK:
            _ACTIVE_COUNT = max(0, _ACTIVE_COUNT - 1)

    # 2. Check if we can open a new connection within pool_size + max_overflow.
    can_create = False
    with _POOL_LOCK:
        if _ACTIVE_COUNT < max_total:
            _ACTIVE_COUNT += 1
            can_create = True

    if can_create:
        try:
            raw_conn = _RAW_CONNECT(*args, **kwargs)
            return _PooledConnectionProxy(raw_conn, pool_ref)
        except Exception:
            with _POOL_LOCK:
                _ACTIVE_COUNT = max(0, _ACTIVE_COUNT - 1)
            raise

    # 3. Pool is at max capacity: wait up to pool_timeout for a returned connection.
    deadline = time.monotonic() + pool_timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise pymysql.OperationalError(
                0,
                f"Connection pool exhausted (max={max_total}, timeout={pool_timeout}s).",
            )
        try:
            raw_conn, _ = pool_ref.get(timeout=remaining)
        except queue.Empty:
            raise pymysql.OperationalError(
                0,
                f"Connection pool timeout after {pool_timeout}s (max={max_total}).",
            )

        if _is_conn_healthy(raw_conn):
            return _PooledConnectionProxy(raw_conn, pool_ref)

        _safe_close_raw(raw_conn)
        with _POOL_LOCK:
            _ACTIVE_COUNT = max(0, _ACTIVE_COUNT - 1)
            if _ACTIVE_COUNT < max_total:
                _ACTIVE_COUNT += 1
                try:
                    new_conn = _RAW_CONNECT(*args, **kwargs)
                    return _PooledConnectionProxy(new_conn, pool_ref)
                except Exception:
                    _ACTIVE_COUNT = max(0, _ACTIVE_COUNT - 1)
                    raise


def close_all_pooled_connections() -> None:
    """Close all idle connections in the pool (called on process exit)."""
    global _ACTIVE_COUNT
    with _POOL_LOCK:
        if _POOL is not None:
            while not _POOL.empty():
                try:
                    conn, _ = _POOL.get_nowait()
                    _safe_close_raw(conn)
                except queue.Empty:
                    break
        _ACTIVE_COUNT = 0


def install_pool() -> None:
    """Hook pymysql.connect so Django's MySQL backend uses the shared pool."""
    global _INSTALLED
    if _INSTALLED:
        return
    pymysql.connect = pooled_connect
    pymysql.Connect = pooled_connect
    _INSTALLED = True
    atexit.register(close_all_pooled_connections)
