from django.contrib import admin

from .models import SportsBet, SportsEvent, StreamingSession


@admin.register(SportsEvent)
class SportsEventAdmin(admin.ModelAdmin):
    list_display = ('external_event_id', 'sport', 'home_team', 'away_team', 'status', 'start_time')
    list_filter = ('sport', 'status')
    search_fields = ('external_event_id', 'home_team', 'away_team', 'tournament')


@admin.register(StreamingSession)
class StreamingSessionAdmin(admin.ModelAdmin):
    list_display = ('id', 'event', 'user', 'stream_status', 'stream_type', 'expires_at', 'created_at')
    list_filter = ('stream_status', 'stream_type')
    search_fields = ('event__external_event_id', 'user__username')


@admin.register(SportsBet)
class SportsBetAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'user',
        'sport',
        'event_name',
        'market_name',
        'runner_name',
        'bet_side',
        'odds',
        'stake',
        'payout_amount',
        'status',
        'placed_at',
    )
    list_filter = ('sport', 'market_type', 'bet_side', 'status')
    search_fields = ('user__username', 'event_id', 'event_name', 'market_id', 'runner_name')

