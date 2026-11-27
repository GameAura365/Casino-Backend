"""
WebSocket Broadcast Helper for Rummy Real-Time Events.
"""
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer


class RummyWebSocketService:
    """Pushes real-time Rummy events to room, game, and private user channel groups."""

    @staticmethod
    def _send_group(group_name: str, event_type: str, data: dict) -> None:
        channel_layer = get_channel_layer()
        if channel_layer is None:
            return
        try:
            async_to_sync(channel_layer.group_send)(
                group_name,
                {
                    'type': 'rummy_event',
                    'payload': {
                        'event': event_type,
                        'data': data,
                    },
                },
            )
        except Exception:
            # Never fail an atomic DB transaction if WebSocket broadcast fails
            pass

    @classmethod
    def broadcast_room(cls, room_id: str, event_type: str, data: dict) -> None:
        cls._send_group(f"rummy_room_{room_id}", event_type, data)

    @classmethod
    def broadcast_game(cls, game_id: str, event_type: str, data: dict) -> None:
        cls._send_group(f"rummy_game_{game_id}", event_type, data)

    @classmethod
    def send_to_user(cls, user_id: int, event_type: str, data: dict) -> None:
        cls._send_group(f"rummy_user_{user_id}", event_type, data)

