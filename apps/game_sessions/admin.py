from django.contrib import admin
from .models import GameParticipant, GameResult, GameSession


class GameParticipantInline(admin.TabularInline):
    model = GameParticipant
    extra = 0
    fields = ('seat_number', 'user', 'is_bot', 'bot_name', 'entry_coins', 'status', 'is_winner', 'rank', 'coins_won')


class GameResultInline(admin.StackedInline):
    model = GameResult
    extra = 0
    fields = ('winner', 'winning_amount', 'platform_fee_collected', 'net_payout', 'is_validated', 'validation_hash')


@admin.register(GameSession)
class GameSessionAdmin(admin.ModelAdmin):
    list_display = ('id', 'session_code', 'room_display_name', 'session_number', 'status', 'total_pot', 'started_at', 'ended_at')
    list_filter = ('status', 'game_room__game')
    search_fields = ('session_code', 'game_room__name', 'room__room_code')
    inlines = [GameParticipantInline, GameResultInline]


@admin.register(GameParticipant)
class GameParticipantAdmin(admin.ModelAdmin):
    list_display = ('id', 'session', 'seat_number', 'display_name', 'entry_coins', 'status', 'is_winner', 'coins_won')
    list_filter = ('status', 'is_winner', 'is_bot')
    search_fields = ('user__username', 'bot_name', 'session__session_code')


@admin.register(GameResult)
class GameResultAdmin(admin.ModelAdmin):
    list_display = ('id', 'session', 'winner', 'winning_amount', 'platform_fee_collected', 'net_payout', 'is_validated', 'completed_at')
    list_filter = ('is_validated',)
    search_fields = ('session__session_code', 'winner__username')
