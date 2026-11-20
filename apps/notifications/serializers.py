"""
Serializers for Notification Domain.
"""
from rest_framework import serializers
from .models import Notification


class NotificationSerializer(serializers.ModelSerializer):
    """
    Detailed serializer for user in-app notifications.
    """
    event_type_display = serializers.CharField(source='get_event_type_display', read_only=True)
    category_display = serializers.CharField(source='get_category_display', read_only=True)

    class Meta:
        model = Notification
        fields = (
            'id',
            'user_id',
            'title',
            'message',
            'notification_type',
            'event_type',
            'event_type_display',
            'category',
            'category_display',
            'data',
            'is_read',
            'read_at',
            'created_at',
        )
        read_only_fields = fields


class UnreadCountSerializer(serializers.Serializer):
    """
    Response schema for unread notification count API.
    """
    unread_count = serializers.IntegerField(
        help_text="Total number of unread notifications for requesting user"
    )


class MarkAllReadResponseSerializer(serializers.Serializer):
    """
    Response schema for mark-all-read API.
    """
    marked_count = serializers.IntegerField(
        help_text="Number of notifications marked as read"
    )
    unread_count = serializers.IntegerField(
        help_text="Remaining unread count (always 0)"
    )
