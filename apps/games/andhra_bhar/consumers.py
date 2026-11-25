"""
Andhra Bhar WebSocket Consumer for Live Countdown and Result Streaming.
"""
import json
import asyncio
from channels.generic.websocket import AsyncWebsocketConsumer
from asgiref.sync import sync_to_async


class AndhraBharConsumer(AsyncWebsocketConsumer):
    """
    WebSocket consumer for /ws/andhra-bhar/<game_id>/
    Pushes real-time countdown ticks and final declared result to connected clients.
    """
    async def connect(self):
        self.game_id = self.scope['url_route']['kwargs']['game_id']
        self.room_group_name = f"andhra_bhar_{self.game_id}"

        await self.channel_layer.group_add(
            self.room_group_name,
            self.channel_name
        )
        await self.accept()

        # Send initial status
        await self.send_status_update()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(
            self.room_group_name,
            self.channel_name
        )

    async def receive(self, text_data):
        try:
            data = json.loads(text_data)
            action = data.get('action')
            if action == 'get_status':
                await self.send_status_update()
            elif action == 'get_result':
                await self.send_result_update()
        except Exception:
            pass

    async def send_status_update(self):
        from .services.andhra_bhar_service import AndhraBharService
        try:
            status_data = await sync_to_async(AndhraBharService.get_game_status)(self.game_id)
            await self.send(text_data=json.dumps({
                "type": "game_status",
                "gameId": status_data["gameId"],
                "remainingTime": status_data["remainingTime"],
                "status": status_data["status"]
            }))
        except Exception as e:
            await self.send(text_data=json.dumps({"type": "error", "message": str(e)}))

    async def send_result_update(self):
        from .services.andhra_bhar_service import AndhraBharService
        try:
            result_data = await sync_to_async(AndhraBharService.declare_result)(self.game_id)
            await self.send(text_data=json.dumps({
                "type": "game_result",
                **result_data
            }))
        except Exception as e:
            await self.send(text_data=json.dumps({"type": "error", "message": str(e)}))

    async def game_update_broadcast(self, event):
        """Handler for group broadcasts."""
        await self.send(text_data=json.dumps(event['payload']))

