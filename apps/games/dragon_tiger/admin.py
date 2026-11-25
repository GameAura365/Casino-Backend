"""
Dragon Tiger Django Admin Configuration.
"""
from django.contrib import admin
from .models import DragonTigerRoom, DragonTigerRound, DragonTigerBet


@admin.register(DragonTigerRoom)
class DragonTigerRoomAdmin(admin.ModelAdmin):
    list_display = ('id', 'room_name', 'status', 'min_bet', 'max_bet', 'sequence_index', 'created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('room_name',)


@admin.register(DragonTigerRound)
class DragonTigerRoundAdmin(admin.ModelAdmin):
    list_display = ('id', 'round_number', 'room', 'status', 'result', 'sequence_outcome', 'started_at', 'completed_at')
    list_filter = ('status', 'result', 'room')
    search_fields = ('round_number',)


@admin.register(DragonTigerBet)
class DragonTigerBetAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'round', 'selection', 'amount', 'payout', 'win_status', 'created_at')
    list_filter = ('selection', 'win_status', 'created_at')
    search_fields = ('user__username', 'round__round_number')

