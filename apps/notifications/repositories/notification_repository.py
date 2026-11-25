"""
Notification Repository.
Encapsulates database access for notifications.
"""
from apps.notifications.models import Notification
from core.exceptions import EntityNotFoundException


class NotificationRepository:
    """Repository handling Notification queries."""

    @classmethod
    def get_user_notifications(cls, user, limit: int = 50):
        return Notification.objects.filter(user=user).order_by('-created_at')[:limit]

    @classmethod
    def get_unread_count(cls, user) -> int:
        return Notification.objects.filter(user=user, is_read=False).count()

    @classmethod
    def get_by_id_and_user(cls, notification_id: int, user) -> Notification:
        notif = Notification.objects.filter(id=notification_id, user=user).first()
        if not notif:
            raise EntityNotFoundException(message=f"Notification #{notification_id} not found.")
        return notif

    @classmethod
    def create_notification(cls, **kwargs) -> Notification:
        return Notification.objects.create(**kwargs)

