"""
Django Channels WebSocket Consumer for Real-Time Rummy Events.
Supports:
- /ws/rummy/room/<room_id>/
- /ws/rummy/game/<game_id>/
Also subscribes authenticated user to `rummy_user_<user_id>` for private hand & wallet updates.
"""
import json
from channels.generic.websocket import AsyncWebsocketConsumer
from asgiref.sync import sync_to_async


class RummyConsumer(AsyncWebsocketConsumer):
    """Real-time WebSocket consumer for Rummy rooms and active matches."""

    async def connect(self):
        kwargs = self.scope['url_route']['kwargs']
        self.room_id = kwargs.get('room_id')
        self.game_id = kwargs.get('game_id')
        self.user = self.scope.get('user')
        self.groups_joined = []

        if self.room_id:
            group = f"rummy_room_{self.room_id}"
            await self.channel_layer.group_add(group, self.channel_name)
            self.groups_joined.append(group)

        if self.game_id:
            group = f"rummy_game_{self.game_id}"
            await self.channel_layer.group_add(group, self.channel_name)
            self.groups_joined.append(group)

        if self.user and getattr(self.user, 'is_authenticated', False):
            user_group = f"rummy_user_{self.user.id}"
            await self.channel_layer.group_add(user_group, self.channel_name)
            self.groups_joined.append(user_group)

        await self.accept()

        if self.game_id and self.user and getattr(self.user, 'is_authenticated', False):
            await self.send_current_status()

    async def disconnect(self, close_code):
        for group in self.groups_joined:
            await self.channel_layer.group_discard(group, self.channel_name)

    async def receive(self, text_data):
        try:
            data = json.loads(text_data)
            action = data.get('action')
            if action == 'get_status' and self.game_id and self.user and self.user.is_authenticated:
                await self.send_current_status()
            elif action == 'ping':
                await self.send(text_data=json.dumps({'event': 'pong'}))
        except Exception:
            pass

    async def send_current_status(self):
        from apps.games.rummy.services import RummyGameService
        try:
            status_data = await sync_to_async(RummyGameService.get_status)(self.user, self.game_id)
            await self.send(text_data=json.dumps({'event': 'game_status', 'data': status_data}, default=str))
        except Exception as exc:
            await self.send(text_data=json.dumps({'event': 'error', 'message': str(exc)}))

    async def rummy_event(self, event):
        """Forwards group broadcast payloads to the WebSocket client."""
        await self.send(text_data=json.dumps(event['payload'], default=str))

