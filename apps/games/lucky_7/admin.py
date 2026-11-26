from django.contrib import admin
from .models import Lucky7Bet


@admin.register(Lucky7Bet)
class Lucky7BetAdmin(admin.ModelAdmin):
    list_display = ('bet_id', 'user', 'bet_type', 'bet_amount', 'dice_1', 'dice_2', 'total', 'result', 'win_status', 'payout', 'created_at')
    list_filter = ('bet_type', 'result', 'win_status', 'created_at')
    search_fields = ('bet_id', 'user__username', 'user__phone')
    readonly_fields = ('created_at', 'updated_at')

