from django.urls import path
from .views import (
    NotificationDeleteView,
    NotificationListView,
    NotificationMarkAllReadView,
    NotificationMarkReadView,
    NotificationUnreadCountView,
)

app_name = 'notifications'

urlpatterns = [
    # Requirement 3: List notifications with filtering & pagination
    path('', NotificationListView.as_view(), name='notification-list'),

    # Requirement 4: Unread notification count
    path('unread-count/', NotificationUnreadCountView.as_view(), name='notification-unread-count'),

    # Requirement 6: Mark all notifications as read
    path('mark-all-read/', NotificationMarkAllReadView.as_view(), name='notification-mark-all-read'),

    # Requirement 5: Mark single notification as read
    path('<int:notification_id>/mark-read/', NotificationMarkReadView.as_view(), name='notification-mark-read'),

    # Delete single notification
    path('<int:notification_id>/', NotificationDeleteView.as_view(), name='notification-delete'),
]
