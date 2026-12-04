"""
Room Service Layer.
Encapsulates all room creation, matchmaking, coin locking/refunds, seat allocation,
and game session launching.
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.games.models import Game, PlatformBanner
from apps.notifications.models import Notification
from apps.notifications.services import NotificationService
from apps.wallets.models import WalletTransaction
from apps.wallets.services import InsufficientBalanceException, WalletService

from .exceptions import (
    AlreadyInRoomException,
    GameNotPlayableException,
    InvalidRoomPasswordException,
    MinPlayersNotMetException,
    NotInRoomException,
    NotRoomHostException,
    RoomFullException,
    RoomNotFoundException,
    RoomNotWaitingException,
)
from .models import (
    GameRoom,
    Room,
    RoomBotConfiguration,
    RoomParticipant,
    RoomPlayer,
    generate_unique_gameroom_code,
    generate_unique_room_code,
)

User = get_user_model()


class RoomService:
    """
    Core service handling room lifecycle and coin reservations.
    """

    @classmethod
    def resolve_room(cls, room_identifier, lock: bool = False) -> Room:
        """
        Resolves a Room by primary key integer or unique room_code string.
        """
        if isinstance(room_identifier, Room):
            if lock:
                return Room.objects.select_for_update().select_related('game', 'created_by').get(id=room_identifier.id)
            return room_identifier

        qs = Room.objects.select_related('game', 'created_by').prefetch_related('participants__user')
        if lock:
            qs = qs.select_for_update()

        try:
            if isinstance(room_identifier, int) or (isinstance(room_identifier, str) and room_identifier.isdigit()):
                return qs.get(id=int(room_identifier))
            return qs.get(room_code__iexact=str(room_identifier).strip())
        except Room.DoesNotExist:
            raise RoomNotFoundException(f"Room '{room_identifier}' not found.")

    @classmethod
    @transaction.atomic
    def create_room(
        cls,
        user: User,
        game: Game | int | str,
        entry_fee_coins: Decimal,
        max_players: int = 6,
        name: str = "",
        min_players: int = 2,
        is_private: bool = False,
        password: str = "",
        custom_rules: dict = None
    ) -> Room:
        """
        Creates a new game room, validates stake boundaries against game settings,
        locks the host's entry fee coins in their wallet, and assigns seat 1 to the host.
        """
        if not user or not user.is_active:
            raise ValidationError({"user": "User account is inactive or invalid."})

        # Resolve Game instance
        if not isinstance(game, Game):
            try:
                if isinstance(game, int) or (isinstance(game, str) and game.isdigit()):
                    game = Game.objects.get(id=int(game))
                else:
                    game = Game.objects.get(slug=str(game).strip())
            except Game.DoesNotExist:
                raise ValidationError({"game": f"Game '{game}' does not exist."})

        # Validate Game playability
        if not game.is_active or game.status != 'ACTIVE':
            raise GameNotPlayableException(
                f"Game '{game.title}' is currently under maintenance or inactive and cannot be played."
            )

        entry_fee_coins = Decimal(str(entry_fee_coins))
        if entry_fee_coins < Decimal('0.00'):
            raise ValidationError({"entry_fee_coins": "Entry fee cannot be negative."})

        # Validate entry stake against Game limits
        if entry_fee_coins < game.min_entry_coins:
            raise ValidationError({
                "entry_fee_coins": f"Entry fee {entry_fee_coins} is below the game minimum of {game.min_entry_coins}."
            })
        if entry_fee_coins > game.max_entry_coins:
            raise ValidationError({
                "entry_fee_coins": f"Entry fee {entry_fee_coins} exceeds the game maximum of {game.max_entry_coins}."
            })

        # Validate player capacities
        min_players = int(min_players or game.min_players or 2)
        max_players = int(max_players or game.max_players or 6)

        if min_players < 2:
            raise ValidationError({"min_players": "Minimum players must be at least 2."})
        if max_players < min_players:
            raise ValidationError({"max_players": "Maximum players cannot be less than minimum players."})
        if min_players < game.min_players:
            raise ValidationError({
                "min_players": f"Minimum players cannot be less than game requirement ({game.min_players})."
            })
        if max_players > game.max_players:
            raise ValidationError({
                "max_players": f"Maximum players cannot exceed game capacity limit ({game.max_players})."
            })
        if game.supported_player_counts and max_players not in game.supported_player_counts:
            raise ValidationError({
                "max_players": f"Capacity {max_players} is not in game's supported player counts {game.supported_player_counts}."
            })

        # Verify host wallet balance
        wallet = WalletService.get_or_create_wallet(user, lock=True)
        if wallet.available_coins < entry_fee_coins:
            raise InsufficientBalanceException({
                "error": "Insufficient available coin balance to create room and pay entry fee.",
                "required": str(entry_fee_coins),
                "available": str(wallet.available_coins)
            })

        room_code = generate_unique_room_code()
        room_name = (name or "").strip() or f"{game.title} Room"

        # Lock entry fee coins from host wallet
        if entry_fee_coins > Decimal('0.00'):
            WalletService.lock_coins(
                user=user,
                amount=entry_fee_coins,
                category=WalletTransaction.Category.GAME_BET,
                description=f"Entry fee locked for room {room_code} ({game.title})",
                reference_id=room_code,
                performed_by=user
            )

        # Create Room record
        room = Room.objects.create(
            room_code=room_code,
            name=room_name,
            game=game,
            created_by=user,
            entry_fee_coins=entry_fee_coins,
            prize_pool_coins=entry_fee_coins,
            platform_fee_percent=game.platform_fee_percent,
            status=Room.Status.WAITING,
            min_players=min_players,
            max_players=max_players,
            current_players_count=1,
            is_private=bool(is_private),
            password=str(password).strip() if is_private else '',
            custom_rules=custom_rules or {}
        )

        # Create host participant at Seat 1
        RoomParticipant.objects.create(
            room=room,
            user=user,
            seat_number=1,
            is_host=True,
            is_ready=True,
            status=RoomParticipant.Status.READY,
            coins_locked=entry_fee_coins
        )

        # Notify host
        NotificationService.create_notification(
            user=user,
            title="Game Room Created",
            message=f"You successfully created room '{room.name}' ({room.room_code}) for {game.title}. Entry fee of {entry_fee_coins} coins reserved.",
            notification_type=Notification.NotificationType.SYSTEM
        )

        return room

    @classmethod
    @transaction.atomic
    def join_room(cls, user: User, room_identifier, password: str = "") -> tuple[Room, RoomParticipant]:
        """
        Allows a player to join an active WAITING game room.
        Verifies balance, locks stake, allocates next open seat, and updates pot.
        """
        if not user or not user.is_active:
            raise ValidationError({"user": "User account is inactive or invalid."})

        room = cls.resolve_room(room_identifier, lock=True)

        if room.status != Room.Status.WAITING:
            raise RoomNotWaitingException(
                f"Room {room.room_code} is currently {room.get_status_display()} and not accepting new players."
            )

        active_participants = room.participants.filter(
            status__in=[RoomParticipant.Status.JOINED, RoomParticipant.Status.READY, RoomParticipant.Status.PLAYING]
        )

        # Prevent duplicate joining
        if active_participants.filter(user=user).exists():
            raise AlreadyInRoomException(f"You have already joined room {room.room_code}.")

        # Check capacity
        if active_participants.count() >= room.max_players:
            raise RoomFullException(f"Room {room.room_code} is full ({room.max_players}/{room.max_players} players).")

        # Validate private room PIN / password
        if room.is_private and room.password:
            if str(password).strip() != room.password:
                raise InvalidRoomPasswordException("Incorrect room password/PIN.")

        # Validate player balance
        wallet = WalletService.get_or_create_wallet(user, lock=True)
        if wallet.available_coins < room.entry_fee_coins:
            raise InsufficientBalanceException({
                "error": "Insufficient available coin balance to pay room entry fee.",
                "required": str(room.entry_fee_coins),
                "available": str(wallet.available_coins)
            })

        # Lock entry fee coins from joining player
        if room.entry_fee_coins > Decimal('0.00'):
            WalletService.lock_coins(
                user=user,
                amount=room.entry_fee_coins,
                category=WalletTransaction.Category.GAME_BET,
                description=f"Entry fee locked to join room {room.room_code}",
                reference_id=room.room_code,
                performed_by=user
            )

        # Allocate next vacant seat number
        occupied_seats = set(active_participants.values_list('seat_number', flat=True))
        seat_number = next(s for s in range(1, room.max_players + 1) if s not in occupied_seats)

        participant = RoomParticipant.objects.create(
            room=room,
            user=user,
            seat_number=seat_number,
            is_host=False,
            is_ready=False,
            status=RoomParticipant.Status.JOINED,
            coins_locked=room.entry_fee_coins
        )

        # Update room cached count and prize pool
        room.current_players_count = room.participants.filter(
            status__in=[RoomParticipant.Status.JOINED, RoomParticipant.Status.READY, RoomParticipant.Status.PLAYING]
        ).count()
        room.prize_pool_coins += room.entry_fee_coins
        room.save(update_fields=['current_players_count', 'prize_pool_coins', 'updated_at'])

        # Notify room host of new player
        if room.created_by and room.created_by != user:
            NotificationService.create_notification(
                user=room.created_by,
                title="Player Joined Room",
                message=f"Player '{user.username}' has joined room {room.room_code} (Seat {seat_number}).",
                notification_type=Notification.NotificationType.SYSTEM
            )

        return room, participant

    @classmethod
    @transaction.atomic
    def leave_room(cls, user: User, room_identifier) -> Room:
        """
        Allows a player to leave a WAITING room.
        Refunds their locked entry fee stake and frees up their seat.
        If host leaves, re-elects oldest participant or cancels room if empty.
        """
        room = cls.resolve_room(room_identifier, lock=True)

        if room.status != Room.Status.WAITING:
            raise RoomNotWaitingException("Cannot leave room after the match has started or completed.")

        participant = room.participants.filter(
            user=user,
            status__in=[RoomParticipant.Status.JOINED, RoomParticipant.Status.READY]
        ).first()

        if not participant:
            raise NotInRoomException("You are not an active participant in this room.")

        locked_amount = participant.coins_locked
        was_host = participant.is_host

        # Refund locked coins
        if locked_amount > Decimal('0.00'):
            WalletService.unlock_coins(
                user=user,
                amount=locked_amount,
                category=WalletTransaction.Category.REFUND,
                description=f"Entry fee refunded upon leaving room {room.room_code}",
                reference_id=room.room_code,
                performed_by=user
            )

        # Remove participant
        participant.delete()

        # Re-fetch active participants
        remaining = list(room.participants.filter(
            status__in=[RoomParticipant.Status.JOINED, RoomParticipant.Status.READY]
        ).order_by('joined_at'))

        if not remaining:
            # No players remain - cancel room
            room.status = Room.Status.CANCELLED
            room.current_players_count = 0
            room.prize_pool_coins = Decimal('0.00')
            room.save(update_fields=['status', 'current_players_count', 'prize_pool_coins', 'updated_at'])
        else:
            room.current_players_count = len(remaining)
            room.prize_pool_coins = max(Decimal('0.00'), room.prize_pool_coins - locked_amount)
            if was_host:
                new_host = remaining[0]
                new_host.is_host = True
                new_host.save(update_fields=['is_host'])
                room.created_by = new_host.user
                NotificationService.create_notification(
                    user=new_host.user,
                    title="Promoted to Room Host",
                    message=f"Previous host left room {room.room_code}. You are now the room host.",
                    notification_type=Notification.NotificationType.SYSTEM
                )
            room.save(update_fields=['created_by', 'current_players_count', 'prize_pool_coins', 'updated_at'])

        return room

    @classmethod
    @transaction.atomic
    def cancel_room(cls, user: User, room_identifier, reason: str = "") -> Room:
        """
        Cancels a WAITING room. Only room host or Platform Admin can cancel.
        Unlocks stakes for all joined participants.
        """
        room = cls.resolve_room(room_identifier, lock=True)

        if room.status != Room.Status.WAITING:
            raise RoomNotWaitingException(f"Only WAITING rooms can be cancelled (current: {room.status}).")

        # Authorization check
        is_admin = getattr(user, 'role', None) == 'ADMIN' or user.is_superuser
        if user != room.created_by and not is_admin:
            raise NotRoomHostException("Only the room host or an administrator can cancel this room.")

        active_participants = room.participants.filter(
            status__in=[RoomParticipant.Status.JOINED, RoomParticipant.Status.READY]
        )

        # Refund all participants
        for p in active_participants:
            if p.coins_locked > Decimal('0.00'):
                WalletService.unlock_coins(
                    user=p.user,
                    amount=p.coins_locked,
                    category=WalletTransaction.Category.REFUND,
                    description=f"Entry stake refunded for cancelled room {room.room_code}",
                    reference_id=room.room_code,
                    performed_by=user
                )
                NotificationService.create_notification(
                    user=p.user,
                    title="Room Cancelled",
                    message=f"Room {room.room_code} was cancelled. Your stake of {p.coins_locked} coins has been returned.",
                    notification_type=Notification.NotificationType.SYSTEM
                )
            p.status = RoomParticipant.Status.LEFT
            p.left_at = timezone.now()
            p.save(update_fields=['status', 'left_at'])

        room.status = Room.Status.CANCELLED
        room.current_players_count = 0
        room.prize_pool_coins = Decimal('0.00')
        room.save(update_fields=['status', 'current_players_count', 'prize_pool_coins', 'updated_at'])

        return room

    @classmethod
    def toggle_ready(cls, user: User, room_identifier) -> RoomParticipant:
        """
        Toggles player ready status in a WAITING room.
        """
        room = cls.resolve_room(room_identifier)
        if room.status != Room.Status.WAITING:
            raise RoomNotWaitingException("Cannot change ready status once match has begun.")

        participant = room.participants.filter(
            user=user,
            status__in=[RoomParticipant.Status.JOINED, RoomParticipant.Status.READY]
        ).first()

        if not participant:
            raise NotInRoomException("You are not an active participant in this room.")

        participant.is_ready = not participant.is_ready
        participant.status = RoomParticipant.Status.READY if participant.is_ready else RoomParticipant.Status.JOINED
        participant.save(update_fields=['is_ready', 'status'])

        return participant

    @classmethod
    @transaction.atomic
    def start_game(cls, user: User, room_identifier) -> tuple[Room, object]:
        """
        Starts the match. Can only be initiated by the room host or Admin.
        Verifies minimum player count, updates room to IN_PROGRESS, and initializes GameSession.
        """
        room = cls.resolve_room(room_identifier, lock=True)

        if room.status != Room.Status.WAITING:
            raise RoomNotWaitingException(f"Cannot start room in '{room.status}' state.")

        is_admin = getattr(user, 'role', None) == 'ADMIN' or user.is_superuser
        if user != room.created_by and not is_admin:
            raise NotRoomHostException("Only the room host or an administrator can start the match.")

        active_participants = list(room.participants.filter(
            status__in=[RoomParticipant.Status.JOINED, RoomParticipant.Status.READY]
        ))

        if len(active_participants) < room.min_players:
            raise MinPlayersNotMetException(
                f"Cannot start room: requires at least {room.min_players} players (currently {len(active_participants)} joined)."
            )

        # Transition Room
        room.status = Room.Status.IN_PROGRESS
        room.started_at = timezone.now()
        room.save(update_fields=['status', 'started_at', 'updated_at'])

        # Initialize GameSession
        from apps.game_sessions.models import GameSession, SessionParticipant
        session = GameSession.objects.create(
            room=room,
            status=GameSession.Status.PLAYING
        )

        for p in active_participants:
            p.status = RoomParticipant.Status.PLAYING
            p.save(update_fields=['status'])
            SessionParticipant.objects.create(
                session=session,
                user=p.user,
                coins_bet=room.entry_fee_coins
            )
            NotificationService.create_notification(
                user=p.user,
                title="Game Started!",
                message=f"The match in room '{room.name}' ({room.room_code}) has started!",
                notification_type=Notification.NotificationType.SYSTEM
            )

        return room, session

    @classmethod
    def list_rooms(cls, filters: dict = None):
        """
        Queries and filters rooms for the lobby.
        """
        filters = filters or {}
        qs = Room.objects.select_related('game', 'created_by').prefetch_related('participants__user')

        game = filters.get('game')
        if game:
            if str(game).isdigit():
                qs = qs.filter(game_id=int(game))
            else:
                qs = qs.filter(game__slug__iexact=str(game))

        status = filters.get('status')
        if status:
            qs = qs.filter(status=status)

        is_private = filters.get('is_private')
        if is_private is not None:
            if str(is_private).lower() in ['true', '1']:
                qs = qs.filter(is_private=True)
            elif str(is_private).lower() in ['false', '0']:
                qs = qs.filter(is_private=False)

        min_entry = filters.get('min_entry')
        if min_entry:
            qs = qs.filter(entry_fee_coins__gte=Decimal(str(min_entry)))

        max_entry = filters.get('max_entry')
        if max_entry:
            qs = qs.filter(entry_fee_coins__lte=Decimal(str(max_entry)))

        search = filters.get('search')
        if search:
            search = str(search).strip()
            qs = qs.filter(room_code__icontains=search) | qs.filter(name__icontains=search)

        return qs.order_by('-created_at')


# ============================================================================
# Admin GameRoom Management Service Layer
# ============================================================================

class AdminGameRoomService:
    """
    Dedicated Service for Admin Room Management.
    Handles GameRoom creation, updates, bot configuration, activation, and seated player inspection.
    """

    @classmethod
    def resolve_game_room(cls, room_identifier, lock: bool = False) -> GameRoom:
        """
        Resolves a GameRoom by integer ID or unique room_code.
        """
        if isinstance(room_identifier, GameRoom):
            if lock:
                return GameRoom.objects.select_for_update().select_related('game', 'created_by', 'bot_config').get(id=room_identifier.id)
            return room_identifier

        qs = GameRoom.objects.select_related('game', 'created_by', 'bot_config').prefetch_related('players__user')
        if lock:
            qs = qs.select_for_update()

        try:
            if isinstance(room_identifier, int) or (isinstance(room_identifier, str) and str(room_identifier).isdigit()):
                return qs.get(id=int(room_identifier))
            return qs.get(room_code__iexact=str(room_identifier).strip())
        except GameRoom.DoesNotExist:
            raise RoomNotFoundException(f"Game room '{room_identifier}' not found.")

    @classmethod
    @transaction.atomic
    def create_game_room(
        cls,
        admin_user: User,
        game: Game | int | str,
        name: str,
        min_entry_coins: Decimal,
        max_entry_coins: Decimal,
        entry_fee_coins: Decimal = None,
        max_players: int = 6,
        min_players: int = 2,
        is_active: bool = True,
        status: str = 'ACTIVE',
        description: str = "",
        custom_rules: dict = None,
        bot_config: dict = None
    ) -> GameRoom:
        """
        1. Create room for a game.
        2. Set room name.
        3. Select game.
        4. Set max player capacity.
        5. Configure bot count.
        6. Set min entry coins.
        7. Set max entry coins.
        8. Set active status.
        """
        # Resolve Game
        if not isinstance(game, Game):
            try:
                if isinstance(game, int) or (isinstance(game, str) and str(game).isdigit()):
                    game = Game.objects.get(id=int(game))
                else:
                    game = Game.objects.get(slug=str(game).strip())
            except Game.DoesNotExist:
                raise ValidationError({"game": f"Game '{game}' does not exist."})

        name = (name or "").strip()
        if not name:
            raise ValidationError({"name": "Room name is required."})

        # Validate duplicate room creation rules for this game
        if GameRoom.objects.filter(game=game, name__iexact=name).exists():
            raise ValidationError({
                "name": f"A room with name '{name}' already exists for game '{game.title}'. Duplicate room names are not allowed."
            })

        # Validate minimum and maximum coin values
        min_entry_coins = Decimal(str(min_entry_coins))
        max_entry_coins = Decimal(str(max_entry_coins))
        entry_fee_coins = Decimal(str(entry_fee_coins)) if entry_fee_coins is not None else min_entry_coins

        if min_entry_coins <= Decimal('0.00'):
            raise ValidationError({"min_entry_coins": "Minimum entry coins must be greater than zero."})
        if max_entry_coins < min_entry_coins:
            raise ValidationError({"max_entry_coins": "Maximum entry coins must be greater than or equal to minimum entry coins."})

        if min_entry_coins < game.min_entry_coins:
            raise ValidationError({
                "min_entry_coins": f"Minimum entry coins ({min_entry_coins}) cannot be less than game floor limit of {game.min_entry_coins}."
            })
        if max_entry_coins > game.max_entry_coins:
            raise ValidationError({
                "max_entry_coins": f"Maximum entry coins ({max_entry_coins}) cannot exceed game ceiling limit of {game.max_entry_coins}."
            })

        if entry_fee_coins < min_entry_coins or entry_fee_coins > max_entry_coins:
            raise ValidationError({
                "entry_fee_coins": f"Entry fee ({entry_fee_coins}) must fall within room entry limits [{min_entry_coins}, {max_entry_coins}]."
            })

        # Validate player capacity and bot count
        min_players = int(min_players or game.min_players or 2)
        max_players = int(max_players or game.max_players or 6)

        if min_players < 2:
            raise ValidationError({"min_players": "Minimum player capacity must be at least 2."})
        if max_players < min_players:
            raise ValidationError({"max_players": "Maximum player capacity cannot be less than minimum player capacity."})
        if min_players < game.min_players:
            raise ValidationError({"min_players": f"Minimum players cannot be lower than game requirement of {game.min_players}."})
        if max_players > game.max_players:
            raise ValidationError({"max_players": f"Maximum players cannot exceed game capacity limit of {game.max_players}."})
        if game.supported_player_counts and max_players not in game.supported_player_counts:
            raise ValidationError({
                "max_players": f"Capacity {max_players} is not in game's supported player counts {game.supported_player_counts}."
            })

        # Validate bot count
        bot_count = 0
        is_bot_allowed = True
        bot_difficulty = RoomBotConfiguration.Difficulty.MEDIUM
        bot_delay = 5
        bot_balance = Decimal('1000.00')

        if bot_config:
            bot_count = int(bot_config.get('bot_count', 0))
            is_bot_allowed = bool(bot_config.get('is_bot_allowed', True))
            bot_difficulty = bot_config.get('bot_difficulty', RoomBotConfiguration.Difficulty.MEDIUM)
            bot_delay = int(bot_config.get('bot_join_delay_seconds', 5))
            if 'bot_min_balance_coins' in bot_config:
                bot_balance = Decimal(str(bot_config['bot_min_balance_coins']))

            if bot_count < 0:
                raise ValidationError({"bot_count": "Bot count cannot be negative."})
            if bot_count >= max_players:
                raise ValidationError({
                    "bot_count": f"Bot count ({bot_count}) must be less than room capacity ({max_players}). At least one seat must remain for human players."
                })

        # Validate active room status against game status
        is_active = bool(is_active)
        status_val = status.upper() if status else ('ACTIVE' if is_active else 'INACTIVE')
        if (is_active or status_val == 'ACTIVE') and (not game.is_active or game.status != 'ACTIVE'):
            raise ValidationError({
                "status": f"Cannot activate room because game '{game.title}' is currently inactive or under maintenance."
            })

        room_code = generate_unique_gameroom_code()

        room = GameRoom.objects.create(
            game=game,
            name=name,
            room_code=room_code,
            description=description.strip(),
            min_entry_coins=min_entry_coins,
            max_entry_coins=max_entry_coins,
            entry_fee_coins=entry_fee_coins,
            min_players=min_players,
            max_players=max_players,
            is_active=is_active,
            status=status_val,
            custom_rules=custom_rules or {},
            created_by=admin_user
        )

        RoomBotConfiguration.objects.create(
            room=room,
            bot_count=bot_count,
            is_bot_allowed=is_bot_allowed,
            bot_difficulty=bot_difficulty,
            bot_join_delay_seconds=bot_delay,
            bot_min_balance_coins=bot_balance
        )

        return room

    @classmethod
    @transaction.atomic
    def update_game_room(
        cls,
        admin_user: User,
        room_identifier,
        name: str = None,
        description: str = None,
        min_entry_coins: Decimal = None,
        max_entry_coins: Decimal = None,
        entry_fee_coins: Decimal = None,
        min_players: int = None,
        max_players: int = None,
        is_active: bool = None,
        status: str = None,
        custom_rules: dict = None,
        bot_config: dict = None
    ) -> GameRoom:
        """
        9. Update room configurations.
        """
        room = cls.resolve_game_room(room_identifier, lock=True)
        game = room.game

        # Name update with duplicate validation
        if name is not None:
            name = name.strip()
            if not name:
                raise ValidationError({"name": "Room name cannot be empty."})
            if name.lower() != room.name.lower():
                if GameRoom.objects.filter(game=game, name__iexact=name).exclude(id=room.id).exists():
                    raise ValidationError({
                        "name": f"A room with name '{name}' already exists for game '{game.title}'."
                    })
            room.name = name

        if description is not None:
            room.description = description.strip()

        # Update entry coin bounds
        if min_entry_coins is not None:
            min_entry_coins = Decimal(str(min_entry_coins))
            if min_entry_coins <= Decimal('0.00'):
                raise ValidationError({"min_entry_coins": "Minimum entry coins must be greater than zero."})
            if min_entry_coins < game.min_entry_coins:
                raise ValidationError({
                    "min_entry_coins": f"Minimum entry coins ({min_entry_coins}) cannot be less than game floor of {game.min_entry_coins}."
                })
            room.min_entry_coins = min_entry_coins

        if max_entry_coins is not None:
            max_entry_coins = Decimal(str(max_entry_coins))
            if max_entry_coins > game.max_entry_coins:
                raise ValidationError({
                    "max_entry_coins": f"Maximum entry coins ({max_entry_coins}) cannot exceed game ceiling of {game.max_entry_coins}."
                })
            room.max_entry_coins = max_entry_coins

        if room.max_entry_coins < room.min_entry_coins:
            raise ValidationError({"max_entry_coins": "Maximum entry coins cannot be less than minimum entry coins."})

        if entry_fee_coins is not None:
            entry_fee_coins = Decimal(str(entry_fee_coins))
            if entry_fee_coins < room.min_entry_coins or entry_fee_coins > room.max_entry_coins:
                raise ValidationError({
                    "entry_fee_coins": f"Entry fee ({entry_fee_coins}) must fall within room limits [{room.min_entry_coins}, {room.max_entry_coins}]."
                })
            room.entry_fee_coins = entry_fee_coins

        # Update player capacities
        if min_players is not None:
            min_players = int(min_players)
            if min_players < 2:
                raise ValidationError({"min_players": "Minimum player capacity must be at least 2."})
            if min_players < game.min_players:
                raise ValidationError({"min_players": f"Minimum players cannot be lower than game requirement of {game.min_players}."})
            room.min_players = min_players

        if max_players is not None:
            max_players = int(max_players)
            if max_players > game.max_players:
                raise ValidationError({"max_players": f"Maximum players cannot exceed game capacity of {game.max_players}."})
            if game.supported_player_counts and max_players not in game.supported_player_counts:
                raise ValidationError({
                    "max_players": f"Capacity {max_players} is not in game's supported player counts {game.supported_player_counts}."
                })
            room.max_players = max_players

        if room.max_players < room.min_players:
            raise ValidationError({"max_players": "Maximum players cannot be less than minimum players."})

        # Update status and active state
        if status is not None:
            status = status.upper()
            if status == 'ACTIVE' and (not game.is_active or game.status != 'ACTIVE'):
                raise ValidationError({"status": f"Cannot activate room because game '{game.title}' is inactive or under maintenance."})
            room.status = status
            room.is_active = (status == 'ACTIVE')

        if is_active is not None:
            if is_active and (not game.is_active or game.status != 'ACTIVE'):
                raise ValidationError({"is_active": f"Cannot activate room because game '{game.title}' is inactive or under maintenance."})
            room.is_active = bool(is_active)
            if not room.is_active and room.status == 'ACTIVE':
                room.status = 'INACTIVE'
            elif room.is_active and room.status != 'ACTIVE':
                room.status = 'ACTIVE'

        if custom_rules is not None:
            room.custom_rules = custom_rules

        room.save()

        # Update bot configuration
        if bot_config is not None:
            b_cfg, _ = RoomBotConfiguration.objects.get_or_create(room=room)
            if 'bot_count' in bot_config:
                bc = int(bot_config['bot_count'])
                if bc < 0:
                    raise ValidationError({"bot_count": "Bot count cannot be negative."})
                if bc >= room.max_players:
                    raise ValidationError({
                        "bot_count": f"Bot count ({bc}) cannot be greater than or equal to maximum room capacity ({room.max_players})."
                    })
                b_cfg.bot_count = bc
            if 'is_bot_allowed' in bot_config:
                b_cfg.is_bot_allowed = bool(bot_config['is_bot_allowed'])
            if 'bot_difficulty' in bot_config:
                b_cfg.bot_difficulty = bot_config['bot_difficulty']
            if 'bot_join_delay_seconds' in bot_config:
                b_cfg.bot_join_delay_seconds = int(bot_config['bot_join_delay_seconds'])
            if 'bot_min_balance_coins' in bot_config:
                b_cfg.bot_min_balance_coins = Decimal(str(bot_config['bot_min_balance_coins']))
            b_cfg.save()
            room.bot_config = b_cfg

        return cls.resolve_game_room(room.id)

    @classmethod
    @transaction.atomic
    def toggle_game_room_status(
        cls,
        admin_user: User,
        room_identifier,
        status: str = None,
        is_active: bool = None
    ) -> GameRoom:
        """
        8. Activate or deactivate rooms.
        """
        room = cls.resolve_game_room(room_identifier, lock=True)
        game = room.game

        if status:
            target_status = status.upper()
            if target_status == 'ACTIVE':
                if not game.is_active or game.status != 'ACTIVE':
                    raise ValidationError(
                        f"Cannot activate room because game '{game.title}' is currently inactive or under maintenance."
                    )
                room.status = 'ACTIVE'
                room.is_active = True
            elif target_status in ['INACTIVE', 'MAINTENANCE']:
                room.status = target_status
                room.is_active = False
            else:
                raise ValidationError({"status": f"Invalid status '{status}'."})
        elif is_active is not None:
            if is_active:
                if not game.is_active or game.status != 'ACTIVE':
                    raise ValidationError(
                        f"Cannot activate room because game '{game.title}' is currently inactive or under maintenance."
                    )
                room.is_active = True
                room.status = 'ACTIVE'
            else:
                room.is_active = False
                room.status = 'INACTIVE'
        else:
            # Toggle current state
            if room.is_active:
                room.is_active = False
                room.status = 'INACTIVE'
            else:
                if not game.is_active or game.status != 'ACTIVE':
                    raise ValidationError(
                        f"Cannot activate room because game '{game.title}' is currently inactive or under maintenance."
                    )
                room.is_active = True
                room.status = 'ACTIVE'

        room.save(update_fields=['is_active', 'status', 'updated_at'])
        return room

    @classmethod
    def list_game_rooms(cls, filters: dict = None):
        """
        Query and filter all platform game rooms for Admin overview or lobby.
        """
        filters = filters or {}
        qs = GameRoom.objects.select_related('game', 'created_by', 'bot_config').prefetch_related('players__user')

        game = filters.get('game')
        if game:
            if str(game).isdigit():
                qs = qs.filter(game_id=int(game))
            else:
                qs = qs.filter(game__slug__iexact=str(game))

        status_val = filters.get('status')
        if status_val:
            qs = qs.filter(status=status_val.upper())

        is_active = filters.get('is_active')
        if is_active is not None:
            if str(is_active).lower() in ['true', '1']:
                qs = qs.filter(is_active=True)
            elif str(is_active).lower() in ['false', '0']:
                qs = qs.filter(is_active=False)

        if filters.get('active_games_only'):
            qs = qs.filter(game__is_active=True, game__status='ACTIVE')

        min_entry = filters.get('min_entry')
        if min_entry:
            qs = qs.filter(min_entry_coins__gte=Decimal(str(min_entry)))

        max_entry = filters.get('max_entry')
        if max_entry:
            qs = qs.filter(max_entry_coins__lte=Decimal(str(max_entry)))

        search = filters.get('search')
        if search:
            search = str(search).strip()
            qs = qs.filter(name__icontains=search) | qs.filter(room_code__icontains=search) | qs.filter(game__title__icontains=search)

        return qs.order_by('-created_at')

    @classmethod
    def get_room_players(cls, room_identifier):
        """
        10. View players currently in rooms.
        """
        room = cls.resolve_game_room(room_identifier)
        return room.players.select_related('user').order_by('seat_number')

    @classmethod
    @transaction.atomic
    def add_player_to_room(
        cls,
        room_identifier,
        user: User = None,
        is_bot: bool = False,
        bot_name: str = "",
        coins_locked: Decimal = Decimal('0.00'),
        status: str = 'ACTIVE'
    ) -> RoomPlayer:
        """
        Adds a human player or bot to a GameRoom seat.
        """
        room = cls.resolve_game_room(room_identifier, lock=True)
        active_count = room.players.filter(status='ACTIVE').count()
        if active_count >= room.max_players:
            raise RoomFullException(f"Room '{room.name}' is already at full capacity ({room.max_players} players).")

        taken_seats = set(room.players.filter(status='ACTIVE').values_list('seat_number', flat=True))
        seat_number = next(s for s in range(1, room.max_players + 1) if s not in taken_seats)

        if not is_bot and user:
            if room.players.filter(user=user, status='ACTIVE').exists():
                raise AlreadyInRoomException(f"User '{user.username}' is already seated in room '{room.name}'.")

        player = RoomPlayer.objects.create(
            room=room,
            user=user if not is_bot else None,
            seat_number=seat_number,
            is_bot=is_bot,
            bot_name=bot_name.strip() if is_bot else '',
            coins_locked=coins_locked,
            status=status
        )
        return player

    @classmethod
    @transaction.atomic
    def remove_player_from_room(cls, room_identifier, player_id: int):
        """
        Removes a player or bot from a GameRoom.
        """
        room = cls.resolve_game_room(room_identifier, lock=True)
        try:
            player = room.players.get(id=player_id)
            player.status = RoomPlayer.Status.LEFT
            player.left_at = timezone.now()
            player.save(update_fields=['status', 'left_at'])
            return player
        except RoomPlayer.DoesNotExist:
            raise ValidationError({"player_id": f"Player with ID {player_id} not found in this room."})


# ============================================================================
# User Game Room Service Layer
# ============================================================================

class UserGameRoomService:
    """
    Dedicated Service for User Game Room interaction:
    1. View available games.
    2. Select a game.
    3. Return available rooms for that game.
    4. Select a room.
    5. Enter coins to play & validate wallet balance.
    6. Check room capacity & prevent overbooking.
    7. Lock entry coins safely using WalletService.
    8. Create room participation record.
    9. Leave before match start with locked coin refund.
    10. Transition participation to ACTIVE when match starts.
    11. Maintain complete room history and audit records.
    """

    @classmethod
    def get_available_games(cls):
        """
        1. User views available games.
        Returns all active playable games with the count of currently available rooms.
        """
        from django.db.models import Count, Q
        return Game.objects.filter(
            is_active=True,
            status='ACTIVE'
        ).annotate(
            active_rooms_count=Count(
                'game_rooms',
                filter=Q(
                    game_rooms__is_active=True,
                    game_rooms__status=GameRoom.Status.ACTIVE,
                    game_rooms__match_status=GameRoom.MatchStatus.WAITING
                )
            )
        ).order_by('title')

    @classmethod
    def get_game_detail(cls, game_identifier) -> Game:
        """
        2. User selects a game.
        Resolves game by primary key or slug and verifies playability.
        """
        try:
            if isinstance(game_identifier, int) or (isinstance(game_identifier, str) and str(game_identifier).isdigit()):
                game = Game.objects.get(id=int(game_identifier))
            else:
                game = Game.objects.get(slug=str(game_identifier).strip())
        except Game.DoesNotExist:
            raise ValidationError({"game": f"Game '{game_identifier}' does not exist."})

        if not game.is_active or game.status != 'ACTIVE':
            raise GameNotPlayableException(
                f"Game '{game.title}' is currently inactive or under maintenance."
            )
        return game

    @classmethod
    def get_available_rooms_for_game(cls, game_identifier, min_coins=None, max_coins=None, search=None):
        """
        3. Backend returns available rooms for selected game.
        Filters only joinable rooms (active game, active room, waiting for players).
        """
        game = cls.get_game_detail(game_identifier)

        qs = GameRoom.objects.filter(
            game=game,
            is_active=True,
            status=GameRoom.Status.ACTIVE,
            match_status=GameRoom.MatchStatus.WAITING
        ).select_related('game', 'bot_config', 'created_by').prefetch_related('players__user')

        if min_coins:
            try:
                qs = qs.filter(min_entry_coins__gte=Decimal(str(min_coins)))
            except Exception:
                pass

        if max_coins:
            try:
                qs = qs.filter(max_entry_coins__lte=Decimal(str(max_coins)))
            except Exception:
                pass

        if search:
            search_str = str(search).strip()
            qs = qs.filter(models.Q(name__icontains=search_str) | models.Q(room_code__icontains=search_str))

        return qs.order_by('-created_at')

    @classmethod
    def resolve_game_room(cls, room_identifier, lock: bool = False) -> GameRoom:
        """
        4. User selects a room.
        Resolves room by id or room_code with optional row-level lock.
        """
        return AdminGameRoomService.resolve_game_room(room_identifier, lock=lock)

    @classmethod
    @transaction.atomic
    def join_game_room(cls, user: User, room_identifier, entry_coins: Decimal) -> tuple[GameRoom, RoomPlayer]:
        """
        Business Flow Steps 4-9:
        - User selects room.
        - User enters coins to play.
        - Validates available wallet balance.
        - Checks room capacity (prevents overbooking).
        - Prevents duplicate room joining.
        - Locks entry coins transaction-safely.
        - Allocates seat and creates room participation record.
        """
        if not user or not user.is_active:
            raise ValidationError({"user": "User account is inactive or invalid."})

        # Row-level lock on the room to prevent race conditions & overbooking
        room = cls.resolve_game_room(room_identifier, lock=True)

        # Validate room status
        if not room.is_active or room.status != GameRoom.Status.ACTIVE:
            raise RoomNotWaitingException(
                f"Room '{room.name}' ({room.room_code}) is currently {room.get_status_display()} and not open for joining."
            )

        # Validate game status
        if not room.game.is_active or room.game.status != 'ACTIVE':
            raise GameNotPlayableException(
                f"Game '{room.game.title}' is currently inactive or under maintenance."
            )

        # Validate match status (only joinable while waiting for players)
        if room.match_status != GameRoom.MatchStatus.WAITING:
            raise RoomNotWaitingException(
                f"Room '{room.name}' match is currently {room.get_match_status_display()} and not accepting new players."
            )

        # Enforce scheduled room open time set by Admin
        is_open, _, open_msg = AdminMatchRoomService.check_room_open_time(room)
        if not is_open:
            raise RoomNotWaitingException(open_msg)

        # Prevent duplicate room joining
        active_participations = room.players.filter(
            user=user,
            status__in=[RoomPlayer.Status.WAITING, RoomPlayer.Status.READY, RoomPlayer.Status.ACTIVE]
        )
        if active_participations.exists():
            existing = active_participations.first()
            raise AlreadyInRoomException(
                f"You have already joined room '{room.name}' at Seat {existing.seat_number}."
            )

        # Check room capacity (prevent overbooking)
        currently_seated = room.players.filter(
            status__in=[RoomPlayer.Status.WAITING, RoomPlayer.Status.READY, RoomPlayer.Status.ACTIVE]
        )
        if currently_seated.count() >= room.max_players:
            raise RoomFullException(
                f"Room '{room.name}' is already at full capacity ({room.max_players}/{room.max_players} players)."
            )

        # Validate entry coins boundaries
        entry_coins = Decimal(str(entry_coins))
        if entry_coins <= Decimal('0.00'):
            raise ValidationError({"entry_coins": "Entry coins must be greater than zero."})

        if entry_coins < room.min_entry_coins:
            raise ValidationError({
                "entry_coins": f"Entry coins ({entry_coins}) is below room minimum of {room.min_entry_coins}."
            })
        if entry_coins > room.max_entry_coins:
            raise ValidationError({
                "entry_coins": f"Entry coins ({entry_coins}) exceeds room maximum of {room.max_entry_coins}."
            })

        # Validate available wallet balance with row-level lock
        wallet = WalletService.get_or_create_wallet(user, lock=True)
        if wallet.available_coins < entry_coins:
            raise InsufficientBalanceException({
                "error": "Insufficient available coin balance to join room.",
                "required": str(entry_coins),
                "available": str(wallet.available_coins)
            })

        # Transaction-safe coin locking
        WalletService.lock_coins(
            user=user,
            amount=entry_coins,
            category=WalletTransaction.Category.GAME_BET,
            description=f"Entry stake locked for room '{room.name}' ({room.room_code})",
            reference_id=room.room_code,
            performed_by=user
        )

        # Allocate the lowest vacant seat number
        occupied_seats = set(currently_seated.values_list('seat_number', flat=True))
        seat_number = next(s for s in range(1, room.max_players + 1) if s not in occupied_seats)

        # Create room participation record
        player = RoomPlayer.objects.create(
            room=room,
            user=user,
            seat_number=seat_number,
            is_bot=False,
            status=RoomPlayer.Status.WAITING,
            coins_locked=entry_coins
        )

        # In-app notification to user
        NotificationService.create_notification(
            user=user,
            title="Joined Game Room",
            message=f"You successfully joined room '{room.name}' ({room.room_code}) at Seat {seat_number}. Entry stake of {entry_coins} coins is locked.",
            notification_type=Notification.NotificationType.SYSTEM
        )

        return room, player

    @classmethod
    @transaction.atomic
    def leave_game_room(cls, user: User, room_identifier) -> tuple[GameRoom, RoomPlayer]:
        """
        Business Flow Steps 10-11:
        - User can leave before the game starts.
        - On leaving, eligible locked coins are released back to available balance.
        - Updates participation record with exit timestamp and refund details.
        """
        room = cls.resolve_game_room(room_identifier, lock=True)

        # Find user's active seated record
        player = room.players.filter(
            user=user,
            status__in=[RoomPlayer.Status.WAITING, RoomPlayer.Status.READY]
        ).first()

        if not player:
            # Check if game already started and user is active
            active_player = room.players.filter(user=user, status=RoomPlayer.Status.ACTIVE).first()
            if active_player or room.match_status == GameRoom.MatchStatus.PLAYING:
                raise ValidationError(
                    "Cannot leave room after the match has started. Locked coins cannot be refunded once the game is active."
                )
            raise NotInRoomException(f"You are not currently seated in room '{room.name}'.")

        # Validate that the match has not started yet
        if room.match_status != GameRoom.MatchStatus.WAITING:
            raise ValidationError("Cannot leave room after the match has started.")

        locked_amount = player.coins_locked

        # Release eligible locked coins back to user available wallet
        if locked_amount > Decimal('0.00'):
            WalletService.unlock_coins(
                user=user,
                amount=locked_amount,
                category=WalletTransaction.Category.REFUND,
                description=f"Entry stake refunded upon leaving room '{room.name}' ({room.room_code})",
                reference_id=room.room_code,
                performed_by=user
            )

        # Update participation record for complete room history
        player.status = RoomPlayer.Status.LEFT
        player.left_at = timezone.now()
        player.coins_refunded = locked_amount
        player.leave_reason = "USER_LEFT_BEFORE_START"
        player.coins_locked = Decimal('0.00')
        player.save(update_fields=['status', 'left_at', 'coins_refunded', 'leave_reason', 'coins_locked'])

        # Notify user
        NotificationService.create_notification(
            user=user,
            title="Left Game Room",
            message=f"You left room '{room.name}'. Your locked stake of {locked_amount} coins has been refunded to your wallet.",
            notification_type=Notification.NotificationType.SYSTEM
        )

        return room, player

    @classmethod
    @transaction.atomic
    def start_game(cls, user: User, room_identifier) -> tuple[GameRoom, list[RoomPlayer]]:
        """
        Business Flow Step 12:
        - When the game starts, participation becomes active.
        - Verifies minimum player count.
        - Updates room match_status to PLAYING.
        - Updates all seated participants' status to ACTIVE.
        """
        room = cls.resolve_game_room(room_identifier, lock=True)

        if not room.is_active or room.status != GameRoom.Status.ACTIVE:
            raise RoomNotWaitingException(f"Room '{room.name}' is inactive or under maintenance.")

        if not room.game.is_active or room.game.status != Game.Status.ACTIVE:
            raise GameNotPlayableException(
                f"Game '{room.game.title}' is disabled by the Casino Manager."
            )

        if room.match_status != GameRoom.MatchStatus.WAITING:
            raise RoomNotWaitingException(
                f"Cannot start room: match is currently {room.get_match_status_display()}."
            )

        # Enforce scheduled room open time set by Admin
        is_open, _, open_msg = AdminMatchRoomService.check_room_open_time(room)
        if not is_open:
            raise RoomNotWaitingException(open_msg)

        seated_players = list(room.players.filter(
            status__in=[RoomPlayer.Status.WAITING, RoomPlayer.Status.READY]
        ))

        if len(seated_players) < room.min_players:
            raise MinPlayersNotMetException(
                f"Cannot start room: requires at least {room.min_players} players (currently {len(seated_players)} seated)."
            )

        # Transition room state
        room.match_status = GameRoom.MatchStatus.PLAYING
        room.started_at = timezone.now()
        room.save(update_fields=['match_status', 'started_at', 'updated_at'])

        # Transition all seated players to ACTIVE status
        for p in seated_players:
            p.status = RoomPlayer.Status.ACTIVE
            p.save(update_fields=['status'])
            if p.user:
                NotificationService.create_notification(
                    user=p.user,
                    title="Game Started!",
                    message=f"The match in room '{room.name}' ({room.room_code}) has officially started! Good luck!",
                    notification_type=Notification.NotificationType.SYSTEM
                )

        return room, seated_players

    @classmethod
    def get_user_room_history(cls, user: User, filters: dict = None):
        """
        Maintain complete room history.
        Retrieves all past and current room participations for a user.
        """
        filters = filters or {}
        qs = RoomPlayer.objects.filter(user=user).select_related(
            'room',
            'room__game',
            'room__created_by'
        ).order_by('-joined_at')

        status_filter = filters.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter.upper())

        game_filter = filters.get('game')
        if game_filter:
            if str(game_filter).isdigit():
                qs = qs.filter(room__game_id=int(game_filter))
            else:
                qs = qs.filter(room__game__slug__iexact=str(game_filter))

        return qs

    @classmethod
    def get_user_active_room(cls, user: User):
        """
        Returns the room player record if the user is currently seated in a room.
        """
        return RoomPlayer.objects.filter(
            user=user,
            status__in=[RoomPlayer.Status.WAITING, RoomPlayer.Status.READY, RoomPlayer.Status.ACTIVE]
        ).select_related('room', 'room__game').first()


# ============================================================================
# Admin Match / Room Management & Hero Section Integration
# ============================================================================

DEFAULT_GAME_BANNERS = {
    'Teen Patti': 'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="400" viewBox="0 0 1200 400"><defs><linearGradient id="g1" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="%230f172a"/><stop offset="50%" stop-color="%231e3a8a"/><stop offset="100%" stop-color="%233b82f6"/></linearGradient></defs><rect width="1200" height="400" fill="url(%23g1)"/><text x="600" y="180" text-anchor="middle" fill="%23ffffff" font-family="system-ui, sans-serif" font-weight="900" font-size="52" letter-spacing="2">TEEN PATTI MASTER</text><text x="600" y="240" text-anchor="middle" fill="%2393c5fd" font-family="system-ui, sans-serif" font-weight="600" font-size="24">6 PLAYERS · CLASSIC MULTIPLAYER ROOM</text></svg>',
    'Rummy': 'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="400" viewBox="0 0 1200 400"><defs><linearGradient id="g2" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="%23064e3b"/><stop offset="50%" stop-color="%23065f46"/><stop offset="100%" stop-color="%2310b981"/></linearGradient></defs><rect width="1200" height="400" fill="url(%23g2)"/><text x="600" y="180" text-anchor="middle" fill="%23ffffff" font-family="system-ui, sans-serif" font-weight="900" font-size="52" letter-spacing="2">ROYAL RUMMY CHAMPION</text><text x="600" y="240" text-anchor="middle" fill="%23a7f3d0" font-family="system-ui, sans-serif" font-weight="600" font-size="24">13-CARD DEALS &amp; POOL RUMMY ARENA</text></svg>',
    'Dragon Tiger': 'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="400" viewBox="0 0 1200 400"><defs><linearGradient id="g3" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="%237f1d1d"/><stop offset="50%" stop-color="%23991b1b"/><stop offset="100%" stop-color="%23ef4444"/></linearGradient></defs><rect width="1200" height="400" fill="url(%23g3)"/><text x="600" y="180" text-anchor="middle" fill="%23ffffff" font-family="system-ui, sans-serif" font-weight="900" font-size="52" letter-spacing="2">DRAGON TIGER LIVE</text><text x="600" y="240" text-anchor="middle" fill="%23fecaca" font-family="system-ui, sans-serif" font-weight="600" font-size="24">FAST-PACED TWO-CARD HIGH DUEL ARENA</text></svg>',
    'Lucky 7': 'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="400" viewBox="0 0 1200 400"><defs><linearGradient id="g4" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="%2378350f"/><stop offset="50%" stop-color="%23b45309"/><stop offset="100%" stop-color="%23f59e0b"/></linearGradient></defs><rect width="1200" height="400" fill="url(%23g4)"/><text x="600" y="180" text-anchor="middle" fill="%23ffffff" font-family="system-ui, sans-serif" font-weight="900" font-size="52" letter-spacing="2">LUCKY 7 CLASSIC</text><text x="600" y="240" text-anchor="middle" fill="%23fde68a" font-family="system-ui, sans-serif" font-weight="600" font-size="24">HIGH-LOW 7 LIVE TABLE ARENA</text></svg>',
    'Andar Bahar': 'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="400" viewBox="0 0 1200 400"><defs><linearGradient id="g5" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="%234c1d95"/><stop offset="50%" stop-color="%236d28d9"/><stop offset="100%" stop-color="%238b5cf6"/></linearGradient></defs><rect width="1200" height="400" fill="url(%23g5)"/><text x="600" y="180" text-anchor="middle" fill="%23ffffff" font-family="system-ui, sans-serif" font-weight="900" font-size="52" letter-spacing="2">ANDAR BAHAR LIVE</text><text x="600" y="240" text-anchor="middle" fill="%23ddd6fe" font-family="system-ui, sans-serif" font-weight="600" font-size="24">INSTANT LIVE KATTI SHOWDOWN</text></svg>',
}


def get_game_slug_and_route(game_title_or_slug: str):
    title = str(game_title_or_slug).lower().strip().replace('-', '').replace(' ', '').replace('_', '')
    if 'teen' in title or 'patti' in title:
        return 'teenpatti', '/casino/teenpatti'
    if 'rummy' in title:
        return 'rummy', '/casino/rummy'
    if 'dragon' in title or 'tiger' in title:
        return 'dragontiger', '/casino/dragontiger'
    if 'lucky' in title or '7' in title:
        return 'lucky7', '/casino/lucky7'
    if 'andar' in title or 'bahar' in title:
        return 'andharbahar', '/casino/andharbahar'
    return 'casino', '/casino'


def ensure_default_games():
    """
    Guarantees standard playable games exist in the local SQLite database so room creation never fails.
    """
    import random
    game_configs = [
        {
            'slug': 'teen-patti',
            'title': 'Teen Patti',
            'game_type': Game.GameType.TEEN_PATTI,
            'min_entry_coins': Decimal('1.00'),
            'max_entry_coins': Decimal('1000000.00'),
            'min_players': 2,
            'max_players': 6,
            'supported_player_counts': [2, 6],
            'is_active': True,
            'status': Game.Status.ACTIVE,
        },
        {
            'slug': 'rummy',
            'title': 'Rummy',
            'game_type': Game.GameType.RUMMY,
            'min_entry_coins': Decimal('1.00'),
            'max_entry_coins': Decimal('1000000.00'),
            'min_players': 2,
            'max_players': 6,
            'supported_player_counts': [2, 6],
            'is_active': True,
            'status': Game.Status.ACTIVE,
        },
        {
            'slug': 'dragon-tiger',
            'title': 'Dragon Tiger',
            'game_type': Game.GameType.CUSTOM,
            'min_entry_coins': Decimal('1.00'),
            'max_entry_coins': Decimal('1000000.00'),
            'min_players': 2,
            'max_players': 100,
            'supported_player_counts': [2, 100],
            'is_active': True,
            'status': Game.Status.ACTIVE,
        },
        {
            'slug': 'lucky-7',
            'title': 'Lucky 7',
            'game_type': Game.GameType.CUSTOM,
            'min_entry_coins': Decimal('1.00'),
            'max_entry_coins': Decimal('1000000.00'),
            'min_players': 2,
            'max_players': 100,
            'supported_player_counts': [2, 100],
            'is_active': True,
            'status': Game.Status.ACTIVE,
        },
        {
            'slug': 'andar-bahar',
            'title': 'Andar Bahar',
            'game_type': Game.GameType.CUSTOM,
            'min_entry_coins': Decimal('1.00'),
            'max_entry_coins': Decimal('1000000.00'),
            'min_players': 2,
            'max_players': 100,
            'supported_player_counts': [2, 100],
            'is_active': True,
            'status': Game.Status.ACTIVE,
        },
    ]

    for cfg in game_configs:
        g = Game.objects.filter(models.Q(slug=cfg['slug']) | models.Q(title__iexact=cfg['title'])).first()
        if not g:
            Game.objects.create(**cfg)
        # Existing games are intentionally never overwritten here. Coin limits and
        # enabled/disabled state are owned by the Casino Manager, so a read-side
        # helper must not silently revert those decisions.


class ManagerGameControlService:
    """
    Casino Manager control over games and Admin-created rooms.

    The manager game list is a merged view:
      * one row per platform Game (global enable/disable + global coin bounds)
      * one row per Admin-created GameRoom (room-specific limits + disable)

    Changes made here are the same records the User Portal reads, so disabling a
    row or changing limits is immediately reflected on the user side.
    """

    CARD_GAME_TYPES = {
        Game.GameType.TEEN_PATTI,
        Game.GameType.RUMMY,
        Game.GameType.POKER,
    }

    @classmethod
    def _category(cls, game: Game) -> str:
        return 'Card Games' if game.game_type in cls.CARD_GAME_TYPES else 'Live Casino'

    @classmethod
    def _is_game_enabled(cls, game: Game) -> bool:
        return bool(game.is_active and game.status == Game.Status.ACTIVE)

    @classmethod
    def _format_game_row(cls, game: Game, room_count: int) -> dict:
        enabled = cls._is_game_enabled(game)
        return {
            'id': f'game-{game.id}',
            'scope': 'game',
            'gameId': game.id,
            'gameTitle': game.title,
            'roomId': None,
            'roomCode': None,
            'title': game.title,
            'provider': 'Mac88',
            'category': cls._category(game),
            'minLimit': float(game.min_entry_coins),
            'maxLimit': float(game.max_entry_coins),
            'status': 'Active' if enabled else 'Inactive',
            'isEnabled': enabled,
            'isGameEnabled': enabled,
            'roomCount': room_count,
            'createdAt': game.created_at.isoformat(),
        }

    @classmethod
    def _format_room_row(cls, room: GameRoom) -> dict:
        game = room.game
        enabled = bool(room.is_active and room.status == GameRoom.Status.ACTIVE)
        return {
            'id': f'room-{room.id}',
            'scope': 'room',
            'gameId': game.id if game else None,
            'gameTitle': game.title if game else 'Casino Room',
            'roomId': room.id,
            'roomCode': room.room_code,
            'title': room.name,
            'provider': 'Mac88',
            'category': cls._category(game) if game else 'Live Casino',
            'minLimit': float(room.min_entry_coins),
            'maxLimit': float(room.max_entry_coins),
            'status': 'Active' if enabled else 'Inactive',
            'isEnabled': enabled,
            'isGameEnabled': cls._is_game_enabled(game) if game else False,
            'roomCount': 0,
            'createdAt': room.created_at.isoformat(),
        }

    @classmethod
    def list_manager_games(cls) -> list:
        ensure_default_games()
        rows = []
        for game in Game.objects.all().order_by('title'):
            rooms = [
                room
                for room in game.game_rooms.all().order_by('-created_at')
                if not (room.custom_rules or {}).get('deleted_by_admin')
            ]
            rows.append(cls._format_game_row(game, len(rooms)))
            rows.extend(cls._format_room_row(room) for room in rooms)
        return rows

    @classmethod
    def _resolve_target(cls, game_key: str):
        key = str(game_key or '').strip()
        if key.startswith('room-'):
            room_id = key[5:]
            if not room_id.isdigit():
                raise ValidationError({'room': 'Invalid room identifier.'})
            try:
                room = GameRoom.objects.select_related('game').get(id=int(room_id))
            except GameRoom.DoesNotExist:
                raise ValidationError({'room': 'Room not found.'})
            return 'room', room

        if key.startswith('game-'):
            game_id = key[5:]
            if not game_id.isdigit():
                raise ValidationError({'game': 'Invalid game identifier.'})
            try:
                game = Game.objects.get(id=int(game_id))
            except Game.DoesNotExist:
                raise ValidationError({'game': 'Game not found.'})
            return 'game', game

        raise ValidationError({'id': 'Expected a row id like "game-1" or "room-12".'})

    @staticmethod
    def _parse_limits(min_limit, max_limit):
        try:
            minimum = Decimal(str(min_limit).strip())
            maximum = Decimal(str(max_limit).strip())
        except Exception:
            raise ValidationError({'limits': 'Coin limits must be numeric values.'})

        if minimum <= Decimal('0.00'):
            raise ValidationError({'minLimit': 'Minimum coin limit must be greater than zero.'})
        if maximum < minimum:
            raise ValidationError({'maxLimit': 'Maximum coin limit must be greater than or equal to the minimum.'})
        return minimum, maximum

    @classmethod
    @transaction.atomic
    def set_limits(cls, game_key: str, min_limit, max_limit) -> dict:
        minimum, maximum = cls._parse_limits(min_limit, max_limit)
        scope, target = cls._resolve_target(game_key)

        if scope == 'game':
            target.min_entry_coins = minimum
            target.max_entry_coins = maximum
            target.save(update_fields=['min_entry_coins', 'max_entry_coins', 'updated_at'])

            # Keep every room inside the manager's global bounds so the User
            # Portal immediately shows limits that respect the manager setting.
            for room in target.game_rooms.all():
                room_min = max(room.min_entry_coins, minimum)
                room_max = min(room.max_entry_coins, maximum)
                if room_min > room_max:
                    room_min, room_max = minimum, maximum
                room.min_entry_coins = room_min
                room.max_entry_coins = room_max
                room.entry_fee_coins = room_min
                room.save(update_fields=[
                    'min_entry_coins', 'max_entry_coins', 'entry_fee_coins', 'updated_at'
                ])
            return cls._format_game_row(target, target.game_rooms.count())

        target.min_entry_coins = minimum
        target.max_entry_coins = maximum
        target.entry_fee_coins = minimum
        target.save(update_fields=[
            'min_entry_coins', 'max_entry_coins', 'entry_fee_coins', 'updated_at'
        ])
        return cls._format_room_row(target)

    @classmethod
    @transaction.atomic
    def set_status(cls, game_key: str, enabled: bool) -> dict:
        enabled = bool(enabled)
        scope, target = cls._resolve_target(game_key)

        if scope == 'game':
            target.is_active = enabled
            target.status = Game.Status.ACTIVE if enabled else Game.Status.INACTIVE
            target.save(update_fields=['is_active', 'status', 'updated_at'])
            return cls._format_game_row(target, target.game_rooms.count())

        target.is_active = enabled
        target.status = GameRoom.Status.ACTIVE if enabled else GameRoom.Status.INACTIVE
        target.save(update_fields=['is_active', 'status', 'updated_at'])
        return cls._format_room_row(target)


class AdminMatchRoomService:
    """
    Dedicated service for Admin Room / Match Management & Hero Section distribution.
    """

    @classmethod
    def resolve_game(cls, game_title_or_id):
        ensure_default_games()
        if isinstance(game_title_or_id, int) or (isinstance(game_title_or_id, str) and str(game_title_or_id).isdigit()):
            return Game.objects.get(id=int(game_title_or_id))

        title_str = str(game_title_or_id).strip()
        g = Game.objects.filter(
            models.Q(title__iexact=title_str) | models.Q(slug__iexact=title_str)
        ).first()
        if not g:
            slug_key, _ = get_game_slug_and_route(title_str)
            g = Game.objects.filter(slug__icontains=slug_key).first()
        if not g:
            g = Game.objects.first()
        return g

    @staticmethod
    def parse_scheduled_datetime(date_time_str: str):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        if not date_time_str:
            return None
        raw = str(date_time_str).strip()
        if raw.endswith('Z'):
            raw = raw[:-1] + '+00:00'
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
        if timezone.is_naive(dt):
            dt = dt.replace(tzinfo=ZoneInfo('Asia/Kolkata'))
        return dt

    @classmethod
    def check_room_open_time(cls, room: GameRoom) -> tuple[bool, object, str]:
        from zoneinfo import ZoneInfo

        custom_rules = room.custom_rules or {}
        date_time_str = custom_rules.get("date_time")
        scheduled_dt = cls.parse_scheduled_datetime(date_time_str)
        if not scheduled_dt:
            return True, None, "Room is open now."

        now = timezone.now()
        local_dt = scheduled_dt.astimezone(ZoneInfo('Asia/Kolkata'))
        formatted = local_dt.strftime('%d %b %Y, %I:%M %p IST')
        if now < scheduled_dt:
            return False, scheduled_dt, f"This room is scheduled and will open at {formatted}."
        return True, scheduled_dt, "Room is open now."

    @classmethod
    def format_match_dto(cls, room: GameRoom) -> dict:
        import random
        from zoneinfo import ZoneInfo
        custom_rules = room.custom_rules or {}
        game_title = room.game.title if room.game else "Casino Room"
        game_slug = room.game.slug if room.game else "teenpatti"
        raw_banner = custom_rules.get("banner_image")
        has_custom_banner = bool(
            raw_banner and isinstance(raw_banner, str) and not raw_banner.startswith("blob:")
        )
        banner_img = raw_banner if has_custom_banner else (
            DEFAULT_GAME_BANNERS.get(game_title)
            or (room.game.banner.url if room.game and room.game.banner else DEFAULT_GAME_BANNERS['Teen Patti'])
        )

        bot_count = 0
        if hasattr(room, 'bot_config') and room.bot_config:
            bot_count = room.bot_config.bot_count
        else:
            bot_count = int(custom_rules.get("bots", 0))

        date_time = custom_rules.get("date_time")
        if not date_time:
            date_time = room.started_at.isoformat() if room.started_at else room.created_at.isoformat()

        is_open_now, scheduled_dt, open_msg = cls.check_room_open_time(room)
        opens_at_display = (
            scheduled_dt.astimezone(ZoneInfo('Asia/Kolkata')).strftime('%d %b %Y, %I:%M %p IST')
            if scheduled_dt else ''
        )

        status_val = custom_rules.get("status") or ("Live" if is_open_now else "Scheduled")
        # Never advertise a future scheduled room as Live, even if it was simulated as joined.
        if not is_open_now:
            status_val = "Scheduled"

        return {
            "id": f"room-{room.id}",
            "roomCode": room.room_code,
            "name": room.name,
            "gameTitle": game_title,
            "gameSlug": game_slug,
            "bannerImage": banner_img,
            "hasCustomBanner": has_custom_banner,
            "dateTime": date_time,
            "opensAtDisplay": opens_at_display,
            "isOpenNow": is_open_now,
            "openMessage": open_msg,
            "seatingCapacity": room.max_players,
            "bots": bot_count,
            "usersPerRoom": int(custom_rules.get("users_per_room", max(1, room.max_players - bot_count))),
            "joinedUsers": int(custom_rules.get("joined_users", 0)),
            "minCoins": float(room.min_entry_coins),
            "maxCoins": float(room.max_entry_coins),
            "status": status_val,
            "gameEnabled": bool(
                room.game
                and room.game.is_active
                and room.game.status == Game.Status.ACTIVE
            ),
            "createdAt": room.created_at.isoformat(),
        }

    @classmethod
    @transaction.atomic
    def create_match(cls, admin_user, data: dict) -> GameRoom:
        import random
        ensure_default_games()
        game_title = data.get("gameTitle") or data.get("game") or "Teen Patti"
        game = cls.resolve_game(game_title)

        # A game disabled by the Casino Manager cannot accept new Admin rooms.
        if not game.is_active or game.status != Game.Status.ACTIVE:
            raise ValueError(
                f"Game '{game.title}' is disabled by the Casino Manager and cannot accept new rooms."
            )

        min_coins = Decimal(str(data.get("minCoins") or data.get("min_entry_coins") or "100.00"))
        max_coins = Decimal(str(data.get("maxCoins") or data.get("max_entry_coins") or "10000.00"))
        if min_coins <= Decimal('0.00'):
            min_coins = Decimal('100.00')
        if max_coins < min_coins:
            max_coins = min_coins * 10

        # Respect the manager's global game bounds when Admin creates a room.
        game_min = game.min_entry_coins
        game_max = game.max_entry_coins
        min_coins = max(min_coins, game_min)
        max_coins = min(max_coins, game_max)
        if max_coins < min_coins:
            min_coins, max_coins = game_min, game_max

        is_card_game = game.title in ['Teen Patti', 'Rummy']
        seating_capacity = int(data.get("seatingCapacity") or data.get("max_players") or (6 if is_card_game else 100))
        bots = int(data.get("bots") or 0)
        users_per_room = int(data.get("usersPerRoom") or (seating_capacity - bots if is_card_game else seating_capacity))

        banner_image = data.get("bannerImage") or data.get("banner_image") or ""
        if not banner_image or banner_image.startswith("blob:"):
            banner_image = DEFAULT_GAME_BANNERS.get(game.title, DEFAULT_GAME_BANNERS['Teen Patti'])

        date_time = data.get("dateTime") or data.get("date_time") or timezone.now().isoformat()
        scheduled_dt = cls.parse_scheduled_datetime(date_time)
        if scheduled_dt is None:
            raise ValueError("Invalid dateTime. Provide a valid ISO 8601 date and time.")
        # Persist a timezone-aware value so the user-facing open-time gate is unambiguous.
        date_time = scheduled_dt.isoformat()
        custom_name = data.get("name") or f"{game.title} Room #{random.randint(100, 999)}"

        # Ensure unique name per game
        base_name = custom_name
        counter = 1
        while GameRoom.objects.filter(game=game, name=custom_name).exists():
            custom_name = f"{base_name} ({counter})"
            counter += 1

        room = GameRoom.objects.create(
            game=game,
            name=custom_name,
            room_code=generate_unique_gameroom_code(),
            description=data.get("description", f"Scheduled {game.title} Room"),
            min_entry_coins=min_coins,
            max_entry_coins=max_coins,
            entry_fee_coins=min_coins,
            min_players=2,
            max_players=seating_capacity,
            is_active=True,
            status=GameRoom.Status.ACTIVE,
            match_status=GameRoom.MatchStatus.WAITING,
            created_by=admin_user if admin_user and getattr(admin_user, 'is_authenticated', False) else None,
            custom_rules={
                "banner_image": banner_image,
                "date_time": date_time,
                "bots": bots,
                "users_per_room": users_per_room,
                "joined_users": 0,
                "status": "Scheduled"
            }
        )

        if bots > 0:
            RoomBotConfiguration.objects.create(
                room=room,
                bot_count=bots,
                is_bot_allowed=True,
                bot_difficulty=RoomBotConfiguration.Difficulty.MEDIUM,
                bot_min_balance_coins=min_coins * 10
            )

        return room

    @classmethod
    def list_matches(cls, search: str = "", game_filter: str = "", active_only_games: bool = False):
        ensure_default_games()
        qs = GameRoom.objects.filter(is_active=True).select_related('game', 'bot_config', 'created_by').order_by('-created_at')
        if active_only_games:
            qs = qs.filter(status=GameRoom.Status.ACTIVE, game__is_active=True, game__status='ACTIVE')
        if search:
            qs = qs.filter(
                models.Q(name__icontains=search) |
                models.Q(room_code__icontains=search) |
                models.Q(game__title__icontains=search)
            )
        if game_filter:
            qs = qs.filter(game__title__iexact=game_filter)
        return qs

    @classmethod
    def resolve_room(cls, room_identifier):
        clean_id = str(room_identifier).strip()
        if clean_id.lower().startswith("room-"):
            clean_id = clean_id[5:]
        if clean_id.isdigit():
            return GameRoom.objects.select_related('game', 'bot_config').get(id=int(clean_id))
        return GameRoom.objects.select_related('game', 'bot_config').get(room_code__iexact=clean_id)

    @classmethod
    def simulate_join(cls, room_identifier):
        room = cls.resolve_room(room_identifier)
        custom_rules = room.custom_rules or {}
        joined = int(custom_rules.get("joined_users", 0)) + 1
        custom_rules["joined_users"] = joined
        custom_rules["status"] = "Live"
        room.custom_rules = custom_rules
        room.match_status = GameRoom.MatchStatus.PLAYING
        room.save(update_fields=['custom_rules', 'match_status', 'updated_at'])
        return room

    @classmethod
    def reset_joined(cls, room_identifier):
        room = cls.resolve_room(room_identifier)
        custom_rules = room.custom_rules or {}
        custom_rules["joined_users"] = 0
        custom_rules["status"] = "Scheduled"
        room.custom_rules = custom_rules
        room.match_status = GameRoom.MatchStatus.WAITING
        room.save(update_fields=['custom_rules', 'match_status', 'updated_at'])
        return room

    @classmethod
    def delete_room(cls, room_identifier):
        room = cls.resolve_room(room_identifier)
        custom_rules = room.custom_rules or {}
        custom_rules['deleted_by_admin'] = True
        room.custom_rules = custom_rules
        room.is_active = False
        room.status = GameRoom.Status.INACTIVE
        room.save(update_fields=['custom_rules', 'is_active', 'status', 'updated_at'])
        return room


def ensure_default_banners():
    if not PlatformBanner.objects.filter(is_active=True).exists():
        svg1 = 'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="400" viewBox="0 0 1200 400"><defs><linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%"><stop offset="0%" stop-color="%230F172A"/><stop offset="100%" stop-color="%232563EB"/></linearGradient></defs><rect width="100%" height="100%" fill="url(%23bg)"/><text x="600" y="160" font-family="system-ui, -apple-system, sans-serif" font-weight="900" font-size="48" fill="%23FFFFFF" text-anchor="middle" letter-spacing="2">LIVE CASINO EXCHANGE</text><text x="600" y="220" font-family="system-ui, -apple-system, sans-serif" font-weight="600" font-size="22" fill="%23E2E8F0" text-anchor="middle">Real-Time Dealers &amp; Instant 24/7 Settlements</text><rect x="500" y="260" width="200" height="38" rx="19" fill="%23FFFFFF" fill-opacity="0.2"/><text x="600" y="285" font-family="system-ui, -apple-system, sans-serif" font-weight="800" font-size="14" fill="%23FFFFFF" text-anchor="middle" letter-spacing="1.5">OFFICIAL EXCLUSIVE</text></svg>'
        svg2 = 'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="400" viewBox="0 0 1200 400"><defs><linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%"><stop offset="0%" stop-color="%23064E3B"/><stop offset="100%" stop-color="%2310B981"/></linearGradient></defs><rect width="100%" height="100%" fill="url(%23bg)"/><text x="600" y="160" font-family="system-ui, -apple-system, sans-serif" font-weight="900" font-size="48" fill="%23FFFFFF" text-anchor="middle" letter-spacing="2">SPORTS BETTING 2026</text><text x="600" y="220" font-family="system-ui, -apple-system, sans-serif" font-weight="600" font-size="22" fill="%23E2E8F0" text-anchor="middle">Zero Commission on Cricket &amp; Premier Leagues</text><rect x="500" y="260" width="200" height="38" rx="19" fill="%23FFFFFF" fill-opacity="0.2"/><text x="600" y="285" font-family="system-ui, -apple-system, sans-serif" font-weight="800" font-size="14" fill="%23FFFFFF" text-anchor="middle" letter-spacing="1.5">TOP ODDS</text></svg>'
        PlatformBanner.objects.create(
            slot_number=1,
            slot_title='Slot 1',
            title='Live Casino Real Dealers',
            subtitle='Real-Time Dealers & Instant 24/7 Settlements',
            tag='OFFICIAL EXCLUSIVE',
            image_url=svg1,
            link_url='/casino',
            is_active=True
        )
        PlatformBanner.objects.create(
            slot_number=2,
            slot_title='Slot 2',
            title='Sports Betting 2026',
            subtitle='Zero Commission on Cricket & Premier Leagues',
            tag='TOP ODDS',
            image_url=svg2,
            link_url='/exchange_sports/cricket',
            is_active=True
        )


class AdminBannerService:
    """
    Dedicated service for Admin Banner Management (CMS Banners).
    """

    @classmethod
    def format_banner_slot(cls, banner: PlatformBanner) -> dict:
        return {
            "id": f"slot_{banner.id}",
            "slotNumber": banner.slot_number,
            "slotTitle": banner.slot_title or f"Slot {banner.slot_number}",
            "section": banner.section,
            "imageUrl": banner.image_url,
            "title": banner.title or f"Banner {banner.slot_number}",
            "linkUrl": banner.link_url or "/casino",
        }

    @classmethod
    def list_banners(cls) -> list:
        ensure_default_banners()
        banners = PlatformBanner.objects.filter(is_active=True).order_by('slot_number', 'id')
        return [cls.format_banner_slot(b) for b in banners]

    @classmethod
    def add_banner(cls, image_url: str, title: str = "", link_url: str = "/casino", tag: str = "OFFICIAL") -> list:
        ensure_default_banners()
        next_slot = PlatformBanner.objects.filter(is_active=True).count() + 1
        PlatformBanner.objects.create(
            slot_number=next_slot,
            slot_title=f"Slot {next_slot}",
            section='main_slider',
            title=title or f"Banner {next_slot}",
            subtitle="Special Promotion & Arena Duel",
            tag=tag or "PROMO",
            image_url=image_url,
            link_url=link_url or "/casino",
            is_active=True
        )
        return cls.list_banners()

    @classmethod
    def resolve_banner(cls, slot_identifier):
        clean_id = str(slot_identifier).strip()
        if clean_id.lower().startswith("slot_"):
            clean_id = clean_id[5:]
        if clean_id.isdigit():
            b = PlatformBanner.objects.filter(id=int(clean_id)).first()
            if b:
                return b
            b = PlatformBanner.objects.filter(slot_number=int(clean_id), is_active=True).first()
            if b:
                return b
        b = PlatformBanner.objects.filter(is_active=True).first()
        if b:
            return b
        raise ValidationError(f"Banner slot '{slot_identifier}' not found.")

    @classmethod
    def update_banner(cls, slot_identifier, image_url: str, title: str = None, link_url: str = None) -> list:
        ensure_default_banners()
        b = cls.resolve_banner(slot_identifier)
        if image_url:
            b.image_url = image_url
        if title is not None:
            b.title = title
        if link_url is not None:
            b.link_url = link_url
        b.save()
        return cls.list_banners()

    @classmethod
    def remove_banner(cls, slot_identifier) -> list:
        ensure_default_banners()
        b = cls.resolve_banner(slot_identifier)
        b.is_active = False
        b.save()

        # Re-number remaining active slots
        remaining = PlatformBanner.objects.filter(is_active=True).order_by('slot_number', 'id')
        for idx, item in enumerate(remaining, start=1):
            if item.slot_number != idx or item.slot_title != f"Slot {idx}":
                item.slot_number = idx
                item.slot_title = f"Slot {idx}"
                item.save(update_fields=['slot_number', 'slot_title', 'updated_at'])

        return cls.list_banners()


class HeroBannerService:
    """
    Public service providing hero banners for the user portal hero section.

    Only Admin-created rooms that actually have an uploaded Create Room banner
    are exposed. Seeded/demo promotional slides and fallback artwork are not
    returned, so the user hero mirrors exactly what Admin uploaded.
    """

    @classmethod
    def get_hero_banners(cls) -> list:
        banners = []

        rooms = (
            GameRoom.objects
            .filter(
                is_active=True,
                status=GameRoom.Status.ACTIVE,
                game__is_active=True,
                game__status=Game.Status.ACTIVE,
            )
            .select_related('game')
            .order_by('-created_at')[:8]
        )
        for r in rooms:
            custom_rules = r.custom_rules or {}
            banner_img = custom_rules.get("banner_image")
            if (
                not banner_img
                or not isinstance(banner_img, str)
                or banner_img.startswith("blob:")
            ):
                # No Admin-uploaded banner for this room: never substitute demo art.
                continue

            game_title = r.game.title if r.game else "Live Game"
            game_slug, game_route = get_game_slug_and_route(game_title)

            status_str = custom_rules.get("status", "Live")
            min_c = int(r.min_entry_coins)
            max_c = int(r.max_entry_coins)

            banners.append({
                "id": f"room-{r.id}",
                "image": banner_img,
                "title": f"{game_title} Live Arena",
                "subtitle": f"Stakes: {min_c:,} – {max_c:,} Coins • {status_str}",
                "link": game_route,
                "category": game_slug,
                "tag": "LIVE ROOM" if status_str.lower() == 'live' else "SCHEDULED",
                "gameTitle": game_title,
                "minCoins": float(r.min_entry_coins),
                "maxCoins": float(r.max_entry_coins),
                "status": status_str,
                "joinedUsers": int(custom_rules.get("joined_users", 0)),
                "dateTime": custom_rules.get("date_time", "")
            })

        return banners



