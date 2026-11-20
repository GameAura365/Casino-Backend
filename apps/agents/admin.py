from django.contrib import admin
from .models import AgentProfile, AgentCoinRequest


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
