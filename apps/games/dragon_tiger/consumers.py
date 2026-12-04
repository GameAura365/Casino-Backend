"""
Dragon Tiger & Casino Manager Real-Time WebSocket Consumer.
Synchronizes:
- 2-second Deal Now countdown
- 18-second authoritative game timer
- Live side-wise bet coin totals (Dragon, Tiger, Tie)
- Manager result declaration open/closed state & result broadcasts
"""
import logging
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

logger = logging.getLogger('apps.games')


class DragonTigerConsumer(AsyncJsonWebsocketConsumer):
    """
    WebSocket consumer for:
    - /ws/dragon-tiger/<room_id>/
    - /ws/casino-manager/live/
    """

    async def connect(self):
        kwargs = self.scope.get('url_route', {}).get('kwargs', {})
        self.room_id = kwargs.get('room_id')
        self.groups_joined = []

        if self.room_id is not None:
            group_name = f"dragon_tiger_room_{self.room_id}"
            await self.channel_layer.group_add(group_name, self.channel_name)
            self.groups_joined.append(group_name)
        else:
            # Casino Manager live monitor joins global live group + default room group
            await self.channel_layer.group_add("casino_manager_live", self.channel_name)
            self.groups_joined.append("casino_manager_live")

        await self.accept()

        snapshot = await self._get_live_snapshot()
        await self.send_json({
            'type': 'round_state',
            **snapshot,
        })

    async def disconnect(self, close_code):
        for group_name in getattr(self, 'groups_joined', []):
            await self.channel_layer.group_discard(group_name, self.channel_name)

    async def receive_json(self, content, **kwargs):
        action = str(content.get('action') or '').strip().lower()
        if action == 'ping':
            await self.send_json({'type': 'pong', 'timestamp': content.get('timestamp')})
        elif action in ('get_state', 'sync', 'refresh'):
            snapshot = await self._get_live_snapshot(room_id=content.get('room_id'))
            await self.send_json({'type': 'round_state', **snapshot})

    async def dragon_tiger_broadcast(self, event):
        payload = event.get('payload') or {}
        await self.send_json(payload)

    @database_sync_to_async
    def _get_live_snapshot(self, room_id=None):
        from apps.games.dragon_tiger.services.dragon_tiger_sync_service import DragonTigerSyncService
        target_room_id = room_id or self.room_id
        return DragonTigerSyncService.get_live_state(
            room_id=int(target_room_id) if target_room_id is not None else None
        )

