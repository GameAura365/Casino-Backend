from django.contrib import admin
from .models import GameRoom, Room, RoomBotConfiguration, RoomParticipant, RoomPlayer


class RoomParticipantInline(admin.TabularInline):
    model = RoomParticipant
    extra = 0
    fields = ('seat_number', 'user', 'is_host', 'is_ready', 'status', 'coins_locked', 'joined_at')
    readonly_fields = ('joined_at',)


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = (
        'room_code',
        'name',
        'game',
        'created_by',
        'entry_fee_coins',
        'prize_pool_coins',
        'current_players_count',
        'max_players',
        'status',
        'is_private',
        'created_at',
    )
    list_filter = ('status', 'game', 'is_private', 'created_at')
    search_fields = ('room_code', 'name', 'created_by__username', 'created_by__email')
    readonly_fields = ('room_code', 'created_at', 'updated_at', 'started_at', 'ended_at')
    inlines = [RoomParticipantInline]


@admin.register(RoomParticipant)
class RoomParticipantAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'room',
        'user',
        'seat_number',
        'is_host',
        'is_ready',
        'status',
        'coins_locked',
        'joined_at',
    )
    list_filter = ('status', 'is_host', 'is_ready', 'joined_at')
    search_fields = ('user__username', 'room__room_code')
    readonly_fields = ('joined_at', 'left_at')


class RoomBotConfigurationInline(admin.StackedInline):
    model = RoomBotConfiguration
    can_delete = False
    verbose_name = "Bot Configuration"
    verbose_name_plural = "Bot Configuration"


class RoomPlayerInline(admin.TabularInline):
    model = RoomPlayer
    extra = 0
    fields = ('seat_number', 'user', 'is_bot', 'bot_name', 'status', 'coins_locked', 'joined_at')
    readonly_fields = ('joined_at',)


@admin.register(GameRoom)
class GameRoomAdmin(admin.ModelAdmin):
    list_display = (
        'room_code',
        'name',
        'game',
        'min_entry_coins',
        'max_entry_coins',
        'max_players',
        'configured_bot_count',
        'current_players_count',
        'is_active',
        'status',
        'created_at',
    )
    list_filter = ('status', 'is_active', 'game', 'created_at')
    search_fields = ('name', 'room_code', 'game__title')
    readonly_fields = ('room_code', 'created_at', 'updated_at')
    inlines = [RoomBotConfigurationInline, RoomPlayerInline]


@admin.register(RoomBotConfiguration)
class RoomBotConfigurationAdmin(admin.ModelAdmin):
    list_display = ('room', 'bot_count', 'is_bot_allowed', 'bot_difficulty', 'bot_join_delay_seconds', 'updated_at')
    list_filter = ('is_bot_allowed', 'bot_difficulty')
    search_fields = ('room__name', 'room__room_code')


@admin.register(RoomPlayer)
class RoomPlayerAdmin(admin.ModelAdmin):
    list_display = ('room', 'seat_number', 'display_name', 'is_bot', 'status', 'coins_locked', 'joined_at')
    list_filter = ('status', 'is_bot', 'joined_at')
    search_fields = ('user__username', 'bot_name', 'room__name', 'room__room_code')
    readonly_fields = ('joined_at', 'left_at')
