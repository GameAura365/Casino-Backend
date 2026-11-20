"""
WebSocket Consumer for Real-Time In-App Notifications.
Ensures notifications are pushed strictly to the target user's dedicated channel group (Requirement 8 & 9).
"""
import logging
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from channels.db import database_sync_to_async

logger = logging.getLogger(__name__)


class NotificationConsumer(AsyncJsonWebsocketConsumer):
    """
    Real-time WebSocket consumer for live user notifications.
    Each connected client joins a private channel group: `user_{user_id}`.
    Notifications sent to `user_{user_id}` are received strictly by this user.
    """

    async def connect(self):
        self.user = self.scope.get("user")

        # Requirement 9: Reject unauthenticated connections immediately
        if not self.user or self.user.is_anonymous:
            logger.warning("NotificationConsumer: Rejected connection from unauthenticated client.")
            await self.close(code=4001)
            return

        # Dedicated isolated user channel group
        self.user_group = f"user_{self.user.id}"

        # Join the private user group
        await self.channel_layer.group_add(
            self.user_group,
            self.channel_name
        )

        # Agent panel joins isolated agent group: agent_<id>
        self.agent_group = None
        if getattr(self.user, 'role', '') == 'AGENT' or getattr(self.user, 'is_agent_role', False):
            self.agent_group = f"agent_{self.user.id}"
            await self.channel_layer.group_add(
                self.agent_group,
                self.channel_name
            )

        await self.accept()

        # Send initial connection handshake with unread count
        unread_count = await self._get_unread_count()
        await self.send_json({
            "type": "connection_established",
            "message": f"Connected to live notifications for {self.user.username}.",
            "user_id": self.user.id,
            "unread_count": unread_count
        })
        logger.info(f"User '{self.user.username}' connected to notifications WebSocket on {self.user_group}.")

    async def disconnect(self, close_code):
        if hasattr(self, "user_group"):
            await self.channel_layer.group_discard(
                self.user_group,
                self.channel_name
            )
        if getattr(self, "agent_group", None):
            await self.channel_layer.group_discard(
                self.agent_group,
                self.channel_name
            )
        logger.info(f"User '{getattr(self.user, 'username', 'Unknown')}' disconnected from {getattr(self, 'user_group', '')} (Code: {close_code}).")

    async def receive_json(self, content, **kwargs):
        """
        Handle incoming WebSocket client messages (ping, mark-read, unread count).
        """
        action = content.get("action", "").lower().strip()

        if action == "ping":
            await self.send_json({"type": "pong", "timestamp": content.get("timestamp")})

        elif action == "get_unread_count":
            count = await self._get_unread_count()
            await self.send_json({
                "type": "unread_count",
                "unread_count": count
            })

        elif action == "mark_read":
            notification_id = content.get("notification_id")
            if notification_id:
                success = await self._mark_notification_read(notification_id)
                new_count = await self._get_unread_count()
                await self.send_json({
                    "type": "mark_read_ack",
                    "notification_id": notification_id,
                    "success": success,
                    "unread_count": new_count
                })

        else:
            await self.send_json({
                "type": "error",
                "message": f"Unrecognized action '{action}'."
            })

    async def notification_message(self, event):
        """
        Event handler called by channel_layer.group_send(f"user_{user_id}", ...).
        Pushes serialized notification JSON to the live client.
        """
        payload = event.get("notification", {})
        await self.send_json({
            "type": "new_notification",
            "notification": payload
        })

    async def send_notification(self, event):
        """Alias handler for send_notification event type."""
        await self.notification_message(event)

    @database_sync_to_async
    def _get_unread_count(self) -> int:
        from apps.notifications.models import Notification
        return Notification.objects.filter(user=self.user, is_read=False).count()

    @database_sync_to_async
    def _mark_notification_read(self, notification_id: int) -> bool:
        from apps.notifications.models import Notification
        from django.utils import timezone
        updated = Notification.objects.filter(
            id=notification_id,
            user=self.user,
            is_read=False
        ).update(is_read=True, read_at=timezone.now())
        return updated > 0

