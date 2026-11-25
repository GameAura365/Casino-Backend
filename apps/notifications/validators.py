"""
Notification Domain Validators.
"""
from rest_framework import serializers


def validate_notification_title(title):
    if not title or not title.strip():
        raise serializers.ValidationError("Notification title cannot be empty.")
    return title.strip()

