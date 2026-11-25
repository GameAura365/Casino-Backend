"""
Andhra Bhar Django Admin Registration.
"""
from django.contrib import admin
from .models.andhra_bhar_models import AndhraBharGameRound


@admin.register(AndhraBharGameRound)
class AndhraBharGameRoundAdmin(admin.ModelAdmin):
    list_display = ('game_id', 'user', 'selected_side', 'bet_amount', 'result', 'game_status', 'payout_amount', 'created_at')
    list_filter = ('selected_side', 'result', 'game_status', 'created_at')
    search_fields = ('game_id', 'user__username', 'user__phone')
    readonly_fields = ('created_at', 'updated_at')

