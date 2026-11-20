"""
Serializers for Room Management domain.
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.games.models import Game
from .models import GameRoom, Room, RoomBotConfiguration, RoomParticipant, RoomPlayer

User = get_user_model()


class RoomParticipantUserSerializer(serializers.ModelSerializer):
    """Compact user profile for table participants."""
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ('id', 'username', 'email', 'full_name', 'role')

    def get_full_name(self, obj):
        name = f"{obj.first_name} {obj.last_name}".strip()
        return name if name else obj.username


class RoomParticipantSerializer(serializers.ModelSerializer):
    """Participant sitting at the game room table."""
    user = RoomParticipantUserSerializer(read_only=True)

    class Meta:
        model = RoomParticipant
        fields = (
            'id',
            'user',
            'seat_number',
            'is_host',
            'is_ready',
            'status',
            'coins_locked',
            'joined_at',
            'left_at',
        )
        read_only_fields = fields


class RoomGameSummarySerializer(serializers.ModelSerializer):
    """Compact game summary embedded in room responses."""
    class Meta:
        model = Game
        fields = (
            'id',
            'title',
            'slug',
            'game_type',
            'min_entry_coins',
            'max_entry_coins',
            'platform_fee_percent',
            'min_players',
            'max_players',
            'supported_player_counts',
        )


class RoomListSerializer(serializers.ModelSerializer):
    """Lobby summary view of a game room."""
    game_title = serializers.ReadOnlyField(source='game.title')
    game_slug = serializers.ReadOnlyField(source='game.slug')
    game_type = serializers.ReadOnlyField(source='game.game_type')
    host_username = serializers.ReadOnlyField(source='created_by.username')
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    net_prize_pool = serializers.ReadOnlyField()
    is_full = serializers.ReadOnlyField()
    can_start = serializers.ReadOnlyField()

    class Meta:
        model = Room
        fields = (
            'id',
            'room_code',
            'name',
            'game',
            'game_title',
            'game_slug',
            'game_type',
            'host_username',
            'entry_fee_coins',
            'prize_pool_coins',
            'net_prize_pool',
            'status',
            'status_display',
            'min_players',
            'max_players',
            'current_players_count',
            'is_private',
            'is_full',
            'can_start',
            'created_at',
        )


class RoomDetailSerializer(serializers.ModelSerializer):
    """Detailed view of a game room including table seats and participant states."""
    game = RoomGameSummarySerializer(read_only=True)
    created_by = RoomParticipantUserSerializer(read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    net_prize_pool = serializers.ReadOnlyField()
    is_full = serializers.ReadOnlyField()
    can_start = serializers.ReadOnlyField()
    participants = RoomParticipantSerializer(many=True, read_only=True)

    # Contextual fields for requesting user
    is_current_user_in_room = serializers.SerializerMethodField()
    current_user_seat = serializers.SerializerMethodField()
    is_current_user_host = serializers.SerializerMethodField()

    class Meta:
        model = Room
        fields = (
            'id',
            'room_code',
            'name',
            'game',
            'created_by',
            'entry_fee_coins',
            'prize_pool_coins',
            'net_prize_pool',
            'platform_fee_percent',
            'status',
            'status_display',
            'min_players',
            'max_players',
            'current_players_count',
            'is_private',
            'is_full',
            'can_start',
            'custom_rules',
            'participants',
            'is_current_user_in_room',
            'current_user_seat',
            'is_current_user_host',
            'started_at',
            'ended_at',
            'created_at',
            'updated_at',
        )

    def _get_current_participant(self, obj):
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return None
        return next((p for p in obj.participants.all() if p.user_id == request.user.id and p.status in [RoomParticipant.Status.JOINED, RoomParticipant.Status.READY, RoomParticipant.Status.PLAYING]), None)

    def get_is_current_user_in_room(self, obj) -> bool:
        return self._get_current_participant(obj) is not None

    def get_current_user_seat(self, obj):
        p = self._get_current_participant(obj)
        return p.seat_number if p else None

    def get_is_current_user_host(self, obj) -> bool:
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return False
        return obj.created_by_id == request.user.id


class RoomCreateSerializer(serializers.Serializer):
    """
    Input validation for creating a new game room.
    """
    game = serializers.PrimaryKeyRelatedField(
        queryset=Game.objects.all(),
        help_text="ID of the game to play"
    )
    name = serializers.CharField(
        max_length=120,
        required=False,
        allow_blank=True,
        help_text="Custom name for the table (optional)"
    )
    entry_fee_coins = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal('0.00'),
        help_text="Required coin stake for each player"
    )
    max_players = serializers.IntegerField(
        required=False,
        default=6,
        min_value=2,
        help_text="Maximum player capacity for the room"
    )
    min_players = serializers.IntegerField(
        required=False,
        default=2,
        min_value=2,
        help_text="Minimum players needed to begin match"
    )
    is_private = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Set to true for private invite-only tables"
    )
    password = serializers.CharField(
        max_length=50,
        required=False,
        allow_blank=True,
        default="",
        help_text="Optional password/PIN for private tables"
    )
    custom_rules = serializers.DictField(
        required=False,
        default=dict,
        help_text="Optional custom parameters (turn timeout, rounds, etc.)"
    )

    def validate(self, attrs):
        game = attrs.get('game')
        entry_fee_coins = attrs.get('entry_fee_coins')
        min_players = attrs.get('min_players', 2)
        max_players = attrs.get('max_players', 6)

        # Validate Game playability
        if not game.is_active or game.status != 'ACTIVE':
            raise serializers.ValidationError({
                "game": f"Game '{game.title}' is currently inactive or under maintenance."
            })

        # Validate entry limits
        if entry_fee_coins < game.min_entry_coins:
            raise serializers.ValidationError({
                "entry_fee_coins": f"Entry fee must be at least {game.min_entry_coins} coins."
            })
        if entry_fee_coins > game.max_entry_coins:
            raise serializers.ValidationError({
                "entry_fee_coins": f"Entry fee cannot exceed {game.max_entry_coins} coins."
            })

        # Validate player capacities
        if min_players < game.min_players:
            raise serializers.ValidationError({
                "min_players": f"Min players cannot be lower than game minimum of {game.min_players}."
            })
        if max_players > game.max_players:
            raise serializers.ValidationError({
                "max_players": f"Max players cannot exceed game capacity of {game.max_players}."
            })
        if max_players < min_players:
            raise serializers.ValidationError({
                "max_players": "Max players must be greater than or equal to min players."
            })

        if game.supported_player_counts and max_players not in game.supported_player_counts:
            raise serializers.ValidationError({
                "max_players": f"Capacity {max_players} is not in game's supported player counts {game.supported_player_counts}."
            })

        return attrs


class RoomJoinSerializer(serializers.Serializer):
    """Input validation for joining a room."""
    password = serializers.CharField(
        max_length=50,
        required=False,
        allow_blank=True,
        default="",
        help_text="Password/PIN if the table is private"
    )


class RoomCancelSerializer(serializers.Serializer):
    """Input validation for cancelling a room."""
    reason = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        default="",
        help_text="Reason for room cancellation"
    )


# ============================================================================
# Admin GameRoom, Bot Configuration & Seated Player Serializers
# ============================================================================

class RoomBotConfigurationSerializer(serializers.ModelSerializer):
    """Serializer for RoomBotConfiguration model."""
    difficulty_display = serializers.CharField(source='get_bot_difficulty_display', read_only=True)

    class Meta:
        model = RoomBotConfiguration
        fields = (
            'id',
            'bot_count',
            'is_bot_allowed',
            'bot_difficulty',
            'difficulty_display',
            'bot_join_delay_seconds',
            'bot_min_balance_coins',
            'created_at',
            'updated_at',
        )
        read_only_fields = ('id', 'created_at', 'updated_at')


class RoomPlayerSerializer(serializers.ModelSerializer):
    """10. View players currently in rooms."""
    user = RoomParticipantUserSerializer(read_only=True)
    display_name = serializers.ReadOnlyField()
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = RoomPlayer
        fields = (
            'id',
            'seat_number',
            'user',
            'is_bot',
            'bot_name',
            'display_name',
            'status',
            'status_display',
            'coins_locked',
            'joined_at',
            'left_at',
        )
        read_only_fields = fields


class GameRoomListSerializer(serializers.ModelSerializer):
    """List overview of GameRooms for Admin catalog and player lobby."""
    game_title = serializers.ReadOnlyField(source='game.title')
    game_slug = serializers.ReadOnlyField(source='game.slug')
    game_type = serializers.ReadOnlyField(source='game.game_type')
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    current_players_count = serializers.ReadOnlyField()
    current_human_count = serializers.ReadOnlyField()
    current_bot_count = serializers.ReadOnlyField()
    configured_bot_count = serializers.ReadOnlyField()
    available_seats = serializers.ReadOnlyField()
    is_full = serializers.ReadOnlyField()

    class Meta:
        model = GameRoom
        fields = (
            'id',
            'room_code',
            'name',
            'game',
            'game_title',
            'game_slug',
            'game_type',
            'min_entry_coins',
            'max_entry_coins',
            'entry_fee_coins',
            'min_players',
            'max_players',
            'configured_bot_count',
            'current_players_count',
            'current_human_count',
            'current_bot_count',
            'available_seats',
            'is_full',
            'is_active',
            'status',
            'status_display',
            'created_at',
        )


class GameRoomDetailSerializer(serializers.ModelSerializer):
    """Full detail view of GameRoom including bot config and seated players."""
    game = RoomGameSummarySerializer(read_only=True)
    created_by = RoomParticipantUserSerializer(read_only=True)
    bot_config = RoomBotConfigurationSerializer(read_only=True)
    players = RoomPlayerSerializer(many=True, read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    current_players_count = serializers.ReadOnlyField()
    current_human_count = serializers.ReadOnlyField()
    current_bot_count = serializers.ReadOnlyField()
    configured_bot_count = serializers.ReadOnlyField()
    available_seats = serializers.ReadOnlyField()
    is_full = serializers.ReadOnlyField()

    class Meta:
        model = GameRoom
        fields = (
            'id',
            'room_code',
            'name',
            'game',
            'description',
            'min_entry_coins',
            'max_entry_coins',
            'entry_fee_coins',
            'min_players',
            'max_players',
            'is_active',
            'status',
            'status_display',
            'custom_rules',
            'bot_config',
            'current_players_count',
            'current_human_count',
            'current_bot_count',
            'configured_bot_count',
            'available_seats',
            'is_full',
            'players',
            'created_by',
            'created_at',
            'updated_at',
        )


class AdminGameRoomCreateSerializer(serializers.Serializer):
    """
    Input validation for creating a new GameRoom.
    """
    game = serializers.PrimaryKeyRelatedField(
        queryset=Game.objects.all(),
        help_text="ID of the game to which this room belongs"
    )
    name = serializers.CharField(
        max_length=120,
        help_text="Room title (must be unique per game)"
    )
    description = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="Optional room description"
    )
    min_entry_coins = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal('0.01'),
        help_text="Minimum coins required to enter"
    )
    max_entry_coins = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal('0.01'),
        help_text="Maximum coin stake allowed"
    )
    entry_fee_coins = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        required=False,
        help_text="Fixed/suggested table entry stake (defaults to min_entry_coins)"
    )
    min_players = serializers.IntegerField(
        required=False,
        default=2,
        min_value=2,
        help_text="Minimum players needed to begin match"
    )
    max_players = serializers.IntegerField(
        required=False,
        default=6,
        min_value=2,
        help_text="Maximum player capacity for the room"
    )
    is_active = serializers.BooleanField(
        required=False,
        default=True,
        help_text="Operational toggle"
    )
    status = serializers.ChoiceField(
        choices=GameRoom.Status.choices,
        required=False,
        default=GameRoom.Status.ACTIVE,
        help_text="Room operational lifecycle status"
    )
    custom_rules = serializers.DictField(
        required=False,
        default=dict,
        help_text="Optional room-specific rules"
    )
    bot_config = serializers.DictField(
        required=False,
        default=dict,
        help_text="Bot configuration dictionary (bot_count, is_bot_allowed, bot_difficulty, etc.)"
    )

    def validate(self, attrs):
        game = attrs.get('game')
        name = attrs.get('name', '').strip()
        min_entry_coins = attrs.get('min_entry_coins')
        max_entry_coins = attrs.get('max_entry_coins')
        entry_fee_coins = attrs.get('entry_fee_coins')
        min_players = attrs.get('min_players', 2)
        max_players = attrs.get('max_players', 6)
        is_active = attrs.get('is_active', True)
        status_val = attrs.get('status', GameRoom.Status.ACTIVE)
        bot_config = attrs.get('bot_config', {})

        # Duplicate room creation rules
        if GameRoom.objects.filter(game=game, name__iexact=name).exists():
            raise serializers.ValidationError({
                "name": f"A room with name '{name}' already exists for game '{game.title}'. Duplicate room names are not allowed."
            })

        # Minimum and maximum coin values
        if max_entry_coins < min_entry_coins:
            raise serializers.ValidationError({
                "max_entry_coins": "Maximum entry coins must be greater than or equal to minimum entry coins."
            })
        if min_entry_coins < game.min_entry_coins:
            raise serializers.ValidationError({
                "min_entry_coins": f"Minimum entry coins ({min_entry_coins}) cannot be lower than game minimum of {game.min_entry_coins}."
            })
        if max_entry_coins > game.max_entry_coins:
            raise serializers.ValidationError({
                "max_entry_coins": f"Maximum entry coins ({max_entry_coins}) cannot exceed game maximum of {game.max_entry_coins}."
            })

        if entry_fee_coins is not None:
            if entry_fee_coins < min_entry_coins or entry_fee_coins > max_entry_coins:
                raise serializers.ValidationError({
                    "entry_fee_coins": f"Entry fee ({entry_fee_coins}) must fall within room entry limits [{min_entry_coins}, {max_entry_coins}]."
                })

        # Player capacity & bot count validation
        if max_players < min_players:
            raise serializers.ValidationError({
                "max_players": "Maximum players cannot be less than minimum players."
            })
        if min_players < game.min_players:
            raise serializers.ValidationError({
                "min_players": f"Minimum players cannot be lower than game requirement of {game.min_players}."
            })
        if max_players > game.max_players:
            raise serializers.ValidationError({
                "max_players": f"Maximum players cannot exceed game capacity of {game.max_players}."
            })
        if game.supported_player_counts and max_players not in game.supported_player_counts:
            raise serializers.ValidationError({
                "max_players": f"Capacity {max_players} is not in game's supported player counts {game.supported_player_counts}."
            })

        bot_count = int(bot_config.get('bot_count', 0)) if bot_config else 0
        if bot_count < 0:
            raise serializers.ValidationError({"bot_config": "Bot count cannot be negative."})
        if bot_count >= max_players:
            raise serializers.ValidationError({
                "bot_config": f"Bot count ({bot_count}) must be less than room capacity ({max_players}). At least one seat must be available for human players."
            })

        # Active room status validation
        if (is_active or status_val == GameRoom.Status.ACTIVE) and (not game.is_active or game.status != 'ACTIVE'):
            raise serializers.ValidationError({
                "status": f"Cannot activate room because game '{game.title}' is currently under maintenance or inactive."
            })

        return attrs


class AdminGameRoomUpdateSerializer(serializers.Serializer):
    """Input validation for updating a GameRoom."""
    name = serializers.CharField(max_length=120, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    min_entry_coins = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal('0.01'), required=False)
    max_entry_coins = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal('0.01'), required=False)
    entry_fee_coins = serializers.DecimalField(max_digits=14, decimal_places=2, required=False)
    min_players = serializers.IntegerField(min_value=2, required=False)
    max_players = serializers.IntegerField(min_value=2, required=False)
    is_active = serializers.BooleanField(required=False)
    status = serializers.ChoiceField(choices=GameRoom.Status.choices, required=False)
    custom_rules = serializers.DictField(required=False)
    bot_config = serializers.DictField(required=False)


class AdminGameRoomToggleStatusSerializer(serializers.Serializer):
    """Input validation for toggling room status."""
    status = serializers.ChoiceField(choices=GameRoom.Status.choices, required=False)
    is_active = serializers.BooleanField(required=False)


# ============================================================================
# User Game Room Serializers
# ============================================================================

class UserAvailableGameSerializer(serializers.ModelSerializer):
    """
    1. User views available games.
    Provides playable game metadata with active room count.
    """
    active_rooms_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Game
        fields = (
            'id',
            'title',
            'slug',
            'game_type',
            'description',
            'min_entry_coins',
            'max_entry_coins',
            'platform_fee_percent',
            'min_players',
            'max_players',
            'supported_player_counts',
            'active_rooms_count',
            'status',
            'is_active',
        )


class UserGameRoomListSerializer(serializers.ModelSerializer):
    """
    3. Backend returns available rooms for selected game.
    Summary view of open tables that users can join.
    """
    game_id = serializers.ReadOnlyField(source='game.id')
    game_title = serializers.ReadOnlyField(source='game.title')
    game_slug = serializers.ReadOnlyField(source='game.slug')
    game_type = serializers.ReadOnlyField(source='game.game_type')
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    match_status_display = serializers.CharField(source='get_match_status_display', read_only=True)
    current_players_count = serializers.ReadOnlyField()
    current_human_count = serializers.ReadOnlyField()
    current_bot_count = serializers.ReadOnlyField()
    configured_bot_count = serializers.ReadOnlyField()
    available_seats = serializers.ReadOnlyField()
    is_full = serializers.ReadOnlyField()
    can_start = serializers.ReadOnlyField()

    class Meta:
        model = GameRoom
        fields = (
            'id',
            'room_code',
            'name',
            'game_id',
            'game_title',
            'game_slug',
            'game_type',
            'description',
            'min_entry_coins',
            'max_entry_coins',
            'entry_fee_coins',
            'min_players',
            'max_players',
            'configured_bot_count',
            'current_players_count',
            'current_human_count',
            'current_bot_count',
            'available_seats',
            'is_full',
            'can_start',
            'status',
            'status_display',
            'match_status',
            'match_status_display',
            'created_at',
        )


class UserGameRoomDetailSerializer(serializers.ModelSerializer):
    """
    4. User selects a room.
    Provides complete table layout, entry stakes, seated players, and requesting user's status.
    """
    game = RoomGameSummarySerializer(read_only=True)
    bot_config = RoomBotConfigurationSerializer(read_only=True)
    players = RoomPlayerSerializer(many=True, read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    match_status_display = serializers.CharField(source='get_match_status_display', read_only=True)
    current_players_count = serializers.ReadOnlyField()
    current_human_count = serializers.ReadOnlyField()
    current_bot_count = serializers.ReadOnlyField()
    configured_bot_count = serializers.ReadOnlyField()
    available_seats = serializers.ReadOnlyField()
    is_full = serializers.ReadOnlyField()
    can_start = serializers.ReadOnlyField()

    is_user_joined = serializers.SerializerMethodField()
    user_seat_number = serializers.SerializerMethodField()
    user_coins_locked = serializers.SerializerMethodField()
    user_participation_status = serializers.SerializerMethodField()

    class Meta:
        model = GameRoom
        fields = (
            'id',
            'room_code',
            'name',
            'description',
            'game',
            'min_entry_coins',
            'max_entry_coins',
            'entry_fee_coins',
            'min_players',
            'max_players',
            'configured_bot_count',
            'current_players_count',
            'current_human_count',
            'current_bot_count',
            'available_seats',
            'is_full',
            'can_start',
            'status',
            'status_display',
            'match_status',
            'match_status_display',
            'custom_rules',
            'bot_config',
            'players',
            'is_user_joined',
            'user_seat_number',
            'user_coins_locked',
            'user_participation_status',
            'started_at',
            'created_at',
        )

    def _get_current_player(self, obj):
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return None
        return obj.players.filter(
            user=request.user,
            status__in=[RoomPlayer.Status.WAITING, RoomPlayer.Status.READY, RoomPlayer.Status.ACTIVE]
        ).first()

    def get_is_user_joined(self, obj) -> bool:
        return self._get_current_player(obj) is not None

    def get_user_seat_number(self, obj):
        p = self._get_current_player(obj)
        return p.seat_number if p else None

    def get_user_coins_locked(self, obj):
        p = self._get_current_player(obj)
        return str(p.coins_locked) if p else None

    def get_user_participation_status(self, obj):
        p = self._get_current_player(obj)
        return p.status if p else None


class UserJoinGameRoomSerializer(serializers.Serializer):
    """
    5. User enters the number of coins to play.
    Validates entry stake input.
    """
    entry_coins = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal('0.01'),
        required=True,
        help_text="Number of coins to stake/play in this room (must fall between min_entry_coins and max_entry_coins)"
    )


class UserRoomPlayerSerializer(serializers.ModelSerializer):
    """
    8 & 9. Representation of player room participation.
    """
    user_username = serializers.ReadOnlyField(source='user.username')
    user_name = serializers.SerializerMethodField()
    room_code = serializers.ReadOnlyField(source='room.room_code')
    room_name = serializers.ReadOnlyField(source='room.name')
    game_title = serializers.ReadOnlyField(source='room.game.title')
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = RoomPlayer
        fields = (
            'id',
            'room_id',
            'room_code',
            'room_name',
            'game_title',
            'user_id',
            'user_username',
            'user_name',
            'seat_number',
            'is_bot',
            'bot_name',
            'display_name',
            'status',
            'status_display',
            'coins_locked',
            'coins_refunded',
            'leave_reason',
            'joined_at',
            'left_at',
        )

    def get_user_name(self, obj):
        if obj.user:
            name = f"{obj.user.first_name} {obj.user.last_name}".strip()
            return name if name else obj.user.username
        return obj.bot_name or "Bot"


class UserRoomHistorySerializer(serializers.ModelSerializer):
    """
    Maintain complete room history for the user.
    """
    room_code = serializers.ReadOnlyField(source='room.room_code')
    room_name = serializers.ReadOnlyField(source='room.name')
    game_title = serializers.ReadOnlyField(source='room.game.title')
    game_slug = serializers.ReadOnlyField(source='room.game.slug')
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = RoomPlayer
        fields = (
            'id',
            'room_id',
            'room_code',
            'room_name',
            'game_title',
            'game_slug',
            'seat_number',
            'status',
            'status_display',
            'coins_locked',
            'coins_refunded',
            'leave_reason',
            'joined_at',
            'left_at',
        )


