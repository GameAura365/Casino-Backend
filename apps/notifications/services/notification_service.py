"""
Notification Business Logic Service.
Handles in-app notification dispatch and channel messaging.
"""
from apps.notifications.repositories import NotificationRepository
from apps.notifications.models import Notification


class NotificationService:
    """Service handling notification dispatch and read states."""

    @classmethod
    def create_notification(cls, user, title: str, message: str, notification_type: str = Notification.NotificationType.SYSTEM, **kwargs):
        notif = NotificationRepository.create_notification(
            user=user,
            title=title,
            message=message,
            notification_type=notification_type,
            **kwargs
        )
        return notif

    @classmethod
    def notify_admins(cls, title: str, message: str, notification_type: str = Notification.NotificationType.SYSTEM, **kwargs):
        from django.contrib.auth import get_user_model
        from django.db.models import Q

        User = get_user_model()
        admins = User.objects.filter(is_active=True).filter(
            Q(role='ADMIN') | Q(is_superuser=True)
        ).distinct()
        return [
            cls.create_notification(
                user=admin,
                title=title,
                message=message,
                notification_type=notification_type,
                **kwargs
            )
            for admin in admins
        ]

    @classmethod
    def mark_as_read(cls, notification_id: int, user):
        notif = NotificationRepository.get_by_id_and_user(notification_id, user)
        notif.mark_as_read()
        return notif

    @classmethod
    def get_unread_count(cls, user) -> int:
        return NotificationRepository.get_unread_count(user)

