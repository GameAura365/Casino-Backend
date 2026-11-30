"""
Notification Views.
Thin controller layer handling requests and responses for user notifications.
"""
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from core.utils import standard_response
from apps.notifications.serializers import NotificationSerializer
from apps.notifications.repositories import NotificationRepository
from apps.notifications.services import NotificationService
from apps.notifications.models import Notification


class NotificationListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        notifs = NotificationRepository.get_user_notifications(request.user)
        serializer = NotificationSerializer(notifs, many=True)
        return standard_response(data=serializer.data, message="Notifications retrieved successfully")


class NotificationUnreadCountView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        count = NotificationService.get_unread_count(request.user)
        return standard_response(data={"unread_count": count}, message="Unread count retrieved")


class NotificationMarkReadView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, notification_id):
        notif = NotificationService.mark_as_read(notification_id, request.user)
        return standard_response(data=NotificationSerializer(notif).data, message="Notification marked as read")

    # Legacy agent panel clients use PATCH on /read/; accept it as an alias.
    def patch(self, request, notification_id):
        return self.post(request, notification_id)


class NotificationMarkAllReadView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
        return standard_response(data=None, message="All notifications marked as read")


class NotificationDeleteView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, notification_id):
        notif = NotificationRepository.get_by_id_and_user(notification_id, request.user)
        notif.delete()
        return standard_response(data=None, message="Notification deleted successfully")
