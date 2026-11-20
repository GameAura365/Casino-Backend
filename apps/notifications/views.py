"""
Views for Notification Domain.
Provides REST APIs for:
- Listing user notifications with filtering & pagination (Requirement 3).
- Unread notification count (Requirement 4).
- Marking a single notification as read (Requirement 5).
- Marking all notifications as read (Requirement 6).
- Deleting notifications.
"""
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from rest_framework import permissions, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Notification
from .serializers import (
    MarkAllReadResponseSerializer,
    NotificationSerializer,
    UnreadCountSerializer,
)
from .services import NotificationService


def standard_response(success=True, message="", data=None, errors=None, status_code=status.HTTP_200_OK):
    payload = {
        "success": success,
        "message": message,
    }
    if data is not None:
        payload["data"] = data
    if errors is not None:
        payload["errors"] = errors
    return Response(payload, status=status_code)


class NotificationPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100


class NotificationListView(APIView):
    """
    Requirement 3: Implement notification list API.
    GET /api/notifications/
    Query parameters:
    - `is_read`: 'true' or 'false' (filters read/unread)
    - `event_type`: filter by specific event (e.g. 'GAME_WIN', 'AGENT_PURCHASE_APPROVED')
    - `category`: filter by category ('ACCOUNT', 'WALLET', 'GAME', 'SYSTEM')
    - `page`: page number
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        is_read_param = request.query_params.get('is_read')
        is_read = None
        if is_read_param is not None:
            if is_read_param.lower() in ['true', '1']:
                is_read = True
            elif is_read_param.lower() in ['false', '0']:
                is_read = False

        event_type = request.query_params.get('event_type')
        category = request.query_params.get('category')

        notifications_qs = NotificationService.get_user_notifications(
            user=request.user,
            is_read=is_read,
            event_type=event_type,
            category=category
        )

        paginator = NotificationPagination()
        page = paginator.paginate_queryset(notifications_qs, request)
        serializer = NotificationSerializer(page, many=True)

        unread_count = NotificationService.get_unread_count(request.user)

        paginated_data = paginator.get_paginated_response(serializer.data).data
        paginated_data['unread_count'] = unread_count

        return standard_response(
            success=True,
            message="Notifications retrieved successfully.",
            data=paginated_data
        )


class NotificationUnreadCountView(APIView):
    """
    Requirement 4: Implement unread notification count API.
    GET /api/notifications/unread-count/
    Returns count of unread notifications for authenticated user.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        count = NotificationService.get_unread_count(request.user)
        return standard_response(
            success=True,
            message=f"You have {count} unread notifications.",
            data={"unread_count": count}
        )


class NotificationMarkReadView(APIView):
    """
    Requirement 5: Implement mark-as-read API.
    POST /api/notifications/<id>/mark-read/
    PATCH /api/notifications/<id>/mark-read/
    Marks a specific notification as read.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, notification_id):
        return self._mark_read(request, notification_id)

    def patch(self, request, notification_id):
        return self._mark_read(request, notification_id)

    def _mark_read(self, request, notification_id):
        try:
            notification = NotificationService.mark_as_read(
                notification_id=notification_id,
                user=request.user
            )
            unread_count = NotificationService.get_unread_count(request.user)
            return standard_response(
                success=True,
                message=f"Notification #{notification.id} marked as read.",
                data={
                    "notification": NotificationSerializer(notification).data,
                    "unread_count": unread_count
                }
            )
        except ObjectDoesNotExist:
            return standard_response(
                success=False,
                message=f"Notification #{notification_id} not found.",
                errors={"detail": f"Notification #{notification_id} not found."},
                status_code=status.HTTP_404_NOT_FOUND
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                errors={"detail": str(e)},
                status_code=status.HTTP_403_FORBIDDEN
            )


class NotificationMarkAllReadView(APIView):
    """
    Requirement 6: Implement mark-all-as-read API.
    POST /api/notifications/mark-all-read/
    Marks all unread notifications for the authenticated user as read.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        marked_count = NotificationService.mark_all_as_read(request.user)
        return standard_response(
            success=True,
            message=f"{marked_count} notifications marked as read.",
            data={
                "marked_count": marked_count,
                "unread_count": 0
            }
        )


class NotificationDeleteView(APIView):
    """
    DELETE /api/notifications/<id>/
    Deletes a notification belonging to authenticated user.
    """
    permission_classes = [permissions.IsAuthenticated]

    def delete(self, request, notification_id):
        try:
            NotificationService.delete_notification(notification_id=notification_id, user=request.user)
            unread_count = NotificationService.get_unread_count(request.user)
            return standard_response(
                success=True,
                message=f"Notification #{notification_id} deleted successfully.",
                data={"unread_count": unread_count}
            )
        except ObjectDoesNotExist:
            return standard_response(
                success=False,
                message=f"Notification #{notification_id} not found.",
                status_code=status.HTTP_404_NOT_FOUND
            )
        except PermissionDenied as e:
            return standard_response(
                success=False,
                message=str(e),
                status_code=status.HTTP_403_FORBIDDEN
            )
