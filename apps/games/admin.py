from django.contrib import admin
from .models import Game


@admin.register(Game)
class GameAdmin(admin.ModelAdmin):
    list_display = (
        'title',
        'slug',
        'game_type',
        'status',
        'is_active',
        'min_entry_coins',
        'max_entry_coins',
        'platform_fee_percent',
        'min_players',
        'max_players',
        'updated_at',
    )
    list_filter = ('status', 'is_active', 'game_type')
    search_fields = ('title', 'slug', 'description')
    prepopulated_fields = {'slug': ('title',)}
    readonly_fields = ('created_at', 'updated_at')
    fieldsets = (
        ('Basic Information', {
            'fields': ('title', 'slug', 'game_type', 'description', 'icon', 'banner')
        }),
        ('Status & Availability', {
            'fields': ('status', 'is_active')
        }),
        ('Coin Entry Limits & Fees', {
            'fields': ('min_entry_coins', 'max_entry_coins', 'platform_fee_percent', 'preset_entry_stakes')
        }),
        ('Rules & Player Counts', {
            'fields': ('min_players', 'max_players', 'supported_player_counts', 'rules_text', 'rules_config')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
