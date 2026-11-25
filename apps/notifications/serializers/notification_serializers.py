"""
Notification Serializers.
"""
from rest_framework import serializers
from apps.notifications.models import Notification


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = (
            'id',
            'title',
            'message',
            'notification_type',
            'event_type',
            'category',
            'data',
            'is_read',
            'read_at',
            'created_at',
        )

