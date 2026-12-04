from django.contrib import admin
from .models import AgentProfile, AgentCoinRequest, AgentSupportRequest, UserSupportRequest


@admin.register(AgentProfile)
class AgentProfileAdmin(admin.ModelAdmin):
    list_display = (
        'agent_code',
        'user',
        'parent_agent',
        'commission_percentage',
        'total_commission_earned',
        'downline_count_display',
        'is_active',
        'created_at',
    )
    list_filter = ('is_active', 'commission_percentage')
    search_fields = ('agent_code', 'user__username', 'user__email', 'user__phone')
    readonly_fields = ('agent_code', 'total_commission_earned', 'created_at', 'updated_at')

    def downline_count_display(self, obj):
        return obj.downline_users_count
    downline_count_display.short_description = "Downline Players"


@admin.register(AgentCoinRequest)
class AgentCoinRequestAdmin(admin.ModelAdmin):
    list_display = (
        'request_id',
        'agent',
        'amount',
        'status',
        'payment_mode',
        'payment_reference',
        'processed_by',
        'processed_at',
        'created_at',
    )
    list_filter = ('status', 'payment_mode', 'created_at')
    search_fields = ('request_id', 'agent__username', 'agent__email', 'payment_reference')
    readonly_fields = ('request_id', 'created_at', 'updated_at')


@admin.register(AgentSupportRequest)
class AgentSupportRequestAdmin(admin.ModelAdmin):
    list_display = (
        'ticket_id',
        'agent',
        'agent_name',
        'phone_number',
        'subject',
        'status',
        'created_at',
    )
    list_filter = ('status', 'created_at')
    search_fields = ('ticket_id', 'agent_name', 'phone_number', 'subject', 'agent__username')
    readonly_fields = ('ticket_id', 'created_at', 'updated_at')


@admin.register(UserSupportRequest)
class UserSupportRequestAdmin(admin.ModelAdmin):
    list_display = (
        'ticket_id',
        'user',
        'user_name',
        'mobile_number',
        'subject',
        'agent',
        'status',
        'created_at',
    )
    list_filter = ('status', 'created_at')
    search_fields = ('ticket_id', 'user_name', 'mobile_number', 'subject', 'agent__username')
    readonly_fields = ('ticket_id', 'created_at', 'updated_at')
