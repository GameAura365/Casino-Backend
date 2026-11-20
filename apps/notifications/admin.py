from django.contrib import admin
from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'title', 'event_type', 'category', 'is_read', 'read_at', 'created_at')
    list_filter = ('event_type', 'category', 'is_read', 'notification_type')
    search_fields = ('user__username', 'title', 'message')
    readonly_fields = ('created_at', 'read_at')
