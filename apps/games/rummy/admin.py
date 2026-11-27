from django.contrib import admin
from .models import RummyRoom, RummyGameSession, RummyPlayerGame


@admin.register(RummyRoom)
class RummyRoomAdmin(admin.ModelAdmin):
    list_display = ('room_name', 'min_bet', 'max_bet', 'max_players', 'status', 'created_at')
    list_filter = ('status',)
    search_fields = ('room_name',)


@admin.register(RummyGameSession)
class RummyGameSessionAdmin(admin.ModelAdmin):
    list_display = ('id', 'room', 'status', 'current_turn', 'winner', 'pot_amount', 'winning_amount', 'is_settled', 'created_at')
    list_filter = ('status', 'is_settled')


@admin.register(RummyPlayerGame)
class RummyPlayerGameAdmin(admin.ModelAdmin):
    list_display = ('user', 'game', 'seat_index', 'bet_amount', 'score', 'status', 'is_winner')
    list_filter = ('status', 'is_winner')

