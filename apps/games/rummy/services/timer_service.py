"""
Turn Countdown Timer Service using Redis + Background Threading.
Broadcasts `timer_updated` every second and triggers auto-play/auto-drop at 0.
"""
import sys
import threading
from typing import Dict
from apps.games.rummy.constants import WS_EVENT_TIMER_UPDATED
from apps.games.rummy.services.redis_state_service import RummyRedisService
from apps.games.rummy.services.ws_broadcast_service import RummyWebSocketService


class RummyTimerService:
    """Manages per-game turn countdown timers."""

    _lock = threading.Lock()
    _active_timers: Dict[str, threading.Event] = {}

    @classmethod
    def start_turn_timer(cls, game_id: str, user_id: int, duration_seconds: int = 30) -> None:
        """Start or restart the turn countdown timer for a game."""
        gid = str(game_id)
        cls.stop_timer(gid)

        RummyRedisService.set_turn_timer(gid, user_id, duration_seconds)

        # In Django test runner, record Redis timer state without spawning lingering daemon threads
        if 'test' in sys.argv:
            return

        stop_event = threading.Event()
        with cls._lock:
            cls._active_timers[gid] = stop_event

        thread = threading.Thread(
            target=cls._run_countdown,
            args=(gid, user_id, duration_seconds, stop_event),
            daemon=True,
            name=f"rummy-timer-{gid[:8]}",
        )
        thread.start()

    @classmethod
    def stop_timer(cls, game_id: str) -> None:
        """Stop any running countdown timer for this game."""
        gid = str(game_id)
        with cls._lock:
            ev = cls._active_timers.pop(gid, None)
            if ev is not None:
                ev.set()
        RummyRedisService.stop_timer(gid)

    @classmethod
    def _run_countdown(cls, game_id: str, user_id: int, duration_seconds: int, stop_event: threading.Event) -> None:
        remaining = duration_seconds
        while remaining > 0 and not stop_event.is_set():
            RummyWebSocketService.broadcast_game(
                game_id,
                WS_EVENT_TIMER_UPDATED,
                {
                    'game_id': game_id,
                    'user_id': user_id,
                    'remaining_seconds': remaining,
                },
            )
            if stop_event.wait(1.0):
                return
            remaining -= 1

        if stop_event.is_set():
            return

        # Timer reached zero -> trigger auto-play / auto-drop
        RummyWebSocketService.broadcast_game(
            game_id,
            WS_EVENT_TIMER_UPDATED,
            {
                'game_id': game_id,
                'user_id': user_id,
                'remaining_seconds': 0,
            },
        )
        try:
            from apps.games.rummy.services.game_service import RummyGameService
            RummyGameService.handle_turn_timeout(game_id, user_id)
        except Exception:
            pass

