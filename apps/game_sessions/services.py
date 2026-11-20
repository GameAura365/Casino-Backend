"""
Game Session Management Service Layer.
Controls the full lifecycle of game sessions, participants, disconnections, cancellations,
auditable results, and multi-session room progression.
All game session operations are strictly controlled by the backend.
"""
import hashlib
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.games.models import Game
from apps.notifications.models import Notification
from apps.notifications.services import NotificationService
from apps.rooms.models import GameRoom, Room, RoomPlayer
from apps.wallets.models import WalletTransaction
from apps.wallets.services import InsufficientBalanceException, WalletService

from .models import GameParticipant, GameResult, GameSession, generate_unique_session_code

User = get_user_model()


class SessionNotFoundException(ValidationError):
    """Raised when a GameSession cannot be resolved."""
    pass


class InvalidSessionStateException(ValidationError):
    """Raised when an operation is invalid for current session state."""
    pass


class ParticipantNotFoundException(ValidationError):
    """Raised when a participant is not found in the session."""
    pass


class GameSessionService:
    """
    Core backend orchestrator for Game Sessions.
    """

    @classmethod
    def resolve_session(cls, session_identifier, lock: bool = False) -> GameSession:
        """
        Resolves a GameSession by integer ID or unique session_code string.
        """
        if isinstance(session_identifier, GameSession):
            if lock:
                return GameSession.objects.select_for_update().select_related(
                    'game_room', 'game_room__game', 'room', 'room__game', 'result'
                ).get(id=session_identifier.id)
            return session_identifier

        qs = GameSession.objects.select_related(
            'game_room', 'game_room__game', 'room', 'room__game', 'result'
        ).prefetch_related('participants__user')

        if lock:
            qs = qs.select_for_update()

        try:
            if isinstance(session_identifier, int) or (isinstance(session_identifier, str) and str(session_identifier).isdigit()):
                return qs.get(id=int(session_identifier))
            return qs.get(session_code__iexact=str(session_identifier).strip())
        except GameSession.DoesNotExist:
            raise SessionNotFoundException(f"Game session '{session_identifier}' does not exist.")

    @classmethod
    @transaction.atomic
    def create_session_for_room(
        cls,
        room_identifier,
        created_by: User = None
    ) -> GameSession:
        """
        Requirement 1: Create game sessions when rooms are ready.
        Requirement 2: Add participating users.
        Requirement 3: Track entry coins for each player.
        Requirement 4: Maintain game start and end times.
        Requirement 5: Track session status.
        Requirement 10: Support multiple sessions for the same room over time.
        """
        from apps.rooms.services import AdminGameRoomService

        # Resolve GameRoom with row-level lock
        game_room = AdminGameRoomService.resolve_game_room(room_identifier, lock=True)

        if not game_room.is_active or game_room.status != GameRoom.Status.ACTIVE:
            raise InvalidSessionStateException(
                f"Cannot create session: room '{game_room.name}' is {game_room.get_status_display()}."
            )

        if not game_room.game.is_active or game_room.game.status != 'ACTIVE':
            raise InvalidSessionStateException(
                f"Cannot create session: game '{game_room.game.title}' is inactive or under maintenance."
            )

        # Check if an existing session is currently active/playing in this room
        active_existing = game_room.sessions.filter(
            status__in=[GameSession.Status.INITIALIZING, GameSession.Status.PLAYING, GameSession.Status.DISRUPTED]
        ).first()
        if active_existing:
            raise InvalidSessionStateException(
                f"Room '{game_room.name}' already has an ongoing session ({active_existing.session_code}). Complete or cancel it first."
            )

        # Retrieve seated participants waiting for match
        seated_players = list(game_room.players.filter(
            status__in=[RoomPlayer.Status.WAITING, RoomPlayer.Status.READY, RoomPlayer.Status.ACTIVE]
        ).order_by('seat_number'))

        if len(seated_players) < game_room.min_players:
            raise ValidationError(
                f"Cannot start session: requires at least {game_room.min_players} players (currently {len(seated_players)} seated)."
            )

        # Requirement 10: Sequence index of this session within the room
        session_number = game_room.sessions.count() + 1
        session_code = generate_unique_session_code()
        platform_fee_percent = game_room.game.platform_fee_percent

        now = timezone.now()

        # Create GameSession
        session = GameSession.objects.create(
            session_code=session_code,
            game_room=game_room,
            session_number=session_number,
            status=GameSession.Status.PLAYING,
            platform_fee_percent=platform_fee_percent,
            started_at=now
        )

        total_pot = Decimal('0.00')

        # Requirement 2 & 3: Add participating users & track entry coins
        for player in seated_players:
            stake = player.coins_locked
            total_pot += stake

            GameParticipant.objects.create(
                session=session,
                user=player.user,
                seat_number=player.seat_number,
                is_bot=player.is_bot,
                bot_name=player.bot_name,
                entry_coins=stake,
                coins_bet=stake,
                status=GameParticipant.Status.ACTIVE,
                joined_at=now
            )

            # Update RoomPlayer status
            player.status = RoomPlayer.Status.ACTIVE
            player.save(update_fields=['status'])

            # Send in-app notification to human players
            if player.user:
                NotificationService.create_notification(
                    user=player.user,
                    title="Game Session Started!",
                    message=f"Session {session.session_code} for '{game_room.name}' has begun. Your stake of {stake} coins is active.",
                    notification_type=Notification.NotificationType.SYSTEM
                )

        # Update session total pot
        session.total_pot = total_pot
        session.save(update_fields=['total_pot'])

        # Update room match state
        game_room.match_status = GameRoom.MatchStatus.PLAYING
        game_room.started_at = now
        game_room.save(update_fields=['match_status', 'started_at', 'updated_at'])

        return session

    @classmethod
    @transaction.atomic
    def add_participant(
        cls,
        session_identifier,
        user: User,
        entry_coins: Decimal = None,
        seat_number: int = None,
        is_bot: bool = False,
        bot_name: str = ""
    ) -> GameParticipant:
        """
        Requirement 2 & 3: Add participating users and track entry coins.
        """
        session = cls.resolve_session(session_identifier, lock=True)

        if session.status not in [GameSession.Status.INITIALIZING, GameSession.Status.PLAYING]:
            raise InvalidSessionStateException(
                f"Cannot add participant to session in '{session.status}' status."
            )

        if not is_bot:
            if not user or not user.is_active:
                raise ValidationError({"user": "User account is invalid or inactive."})

            if session.participants.filter(user=user).exists():
                raise ValidationError({"user": f"User '{user.username}' is already in this session."})

        # Determine seat number
        occupied_seats = set(session.participants.values_list('seat_number', flat=True))
        if seat_number is None:
            max_cap = session.game_room.max_players if session.game_room else 6
            seat_number = next((s for s in range(1, max_cap + 1) if s not in occupied_seats), len(occupied_seats) + 1)
        elif seat_number in occupied_seats:
            raise ValidationError({"seat_number": f"Seat number {seat_number} is already occupied."})

        entry_coins = Decimal(str(entry_coins or Decimal('0.00')))

        participant = GameParticipant.objects.create(
            session=session,
            user=user if not is_bot else None,
            seat_number=seat_number,
            is_bot=is_bot,
            bot_name=bot_name.strip() if is_bot else '',
            entry_coins=entry_coins,
            coins_bet=entry_coins,
            status=GameParticipant.Status.ACTIVE
        )

        session.total_pot += entry_coins
        session.save(update_fields=['total_pot', 'updated_at'])

        return participant

    @classmethod
    @transaction.atomic
    def handle_player_disconnection(
        cls,
        session_identifier,
        user: User,
        reason: str = "Connection lost"
    ) -> GameParticipant:
        """
        Requirement 6: Handle player disconnections.
        Marks participant as DISCONNECTED and records exact disconnection timestamp.
        If all active human players disconnect, flags session as DISRUPTED.
        """
        session = cls.resolve_session(session_identifier, lock=True)

        if session.status not in [GameSession.Status.PLAYING, GameSession.Status.DISRUPTED]:
            raise InvalidSessionStateException(
                f"Cannot report disconnection: session is in '{session.status}' state."
            )

        participant = session.participants.filter(
            user=user,
            status__in=[GameParticipant.Status.JOINED, GameParticipant.Status.ACTIVE, GameParticipant.Status.RECONNECTED]
        ).first()

        if not participant:
            raise ParticipantNotFoundException(
                f"User '{user.username}' is not an active participant in session {session.session_code}."
            )

        now = timezone.now()
        participant.status = GameParticipant.Status.DISCONNECTED
        participant.disconnected_at = now
        participant.disconnection_reason = str(reason).strip() or "Connection dropped"
        participant.save(update_fields=['status', 'disconnected_at', 'disconnection_reason'])

        # Check remaining active human players
        active_humans = session.participants.filter(
            is_bot=False,
            status__in=[GameParticipant.Status.JOINED, GameParticipant.Status.ACTIVE, GameParticipant.Status.RECONNECTED]
        ).count()

        if active_humans == 0:
            session.status = GameSession.Status.DISRUPTED
            session.save(update_fields=['status', 'updated_at'])

        # Notify user of disconnection status
        NotificationService.create_notification(
            user=user,
            title="Connection Interrupted",
            message=f"You disconnected from game session {session.session_code}. Reconnect to avoid forfeiting.",
            notification_type=Notification.NotificationType.SYSTEM
        )

        return participant

    @classmethod
    @transaction.atomic
    def handle_player_reconnection(
        cls,
        session_identifier,
        user: User
    ) -> GameParticipant:
        """
        Handles player reconnection back into an ongoing session.
        Restores participant status to ACTIVE and un-disrupts session if paused.
        """
        session = cls.resolve_session(session_identifier, lock=True)

        if session.status not in [GameSession.Status.PLAYING, GameSession.Status.DISRUPTED]:
            raise InvalidSessionStateException(
                f"Cannot reconnect: session is in '{session.status}' state."
            )

        participant = session.participants.filter(
            user=user,
            status=GameParticipant.Status.DISCONNECTED
        ).first()

        if not participant:
            raise ParticipantNotFoundException(
                f"User '{user.username}' does not have a disconnected status in session {session.session_code}."
            )

        now = timezone.now()
        participant.status = GameParticipant.Status.ACTIVE
        participant.reconnected_at = now
        participant.save(update_fields=['status', 'reconnected_at'])

        # If session was disrupted, restore to PLAYING
        if session.status == GameSession.Status.DISRUPTED:
            session.status = GameSession.Status.PLAYING
            session.save(update_fields=['status', 'updated_at'])

        NotificationService.create_notification(
            user=user,
            title="Reconnected Successfully",
            message=f"You have reconnected to session {session.session_code} at Seat {participant.seat_number}.",
            notification_type=Notification.NotificationType.SYSTEM
        )

        return participant

    @classmethod
    @transaction.atomic
    def cancel_game_session(
        cls,
        session_identifier,
        reason: str = "Match cancelled by system",
        cancelled_by: User = None
    ) -> GameSession:
        """
        Requirement 7: Handle game cancellations & 100% refund.
        Delegates to CoinSettlementService for unified refund guarantees.
        """
        from .settlement_service import CoinSettlementService
        session, _, _ = CoinSettlementService.settle_game_session(
            session_identifier=session_identifier,
            outcome_type="CANCELLED",
            cancellation_reason=reason,
            round_data={"reason": reason},
            settled_by=cancelled_by,
            raise_if_settled=True
        )
        return session

    @classmethod
    @transaction.atomic
    def complete_game_session(
        cls,
        session_identifier,
        winner_user: User,
        result_summary: dict = None,
        validated_by: User = None
    ) -> tuple[GameSession, GameResult]:
        """
        Requirement 9: Validate game completion & coin settlement.
        Delegates to CoinSettlementService for unified settlement guarantees.
        """
        from .settlement_service import CoinSettlementService
        session, result, _ = CoinSettlementService.settle_game_session(
            session_identifier=session_identifier,
            outcome_type="WIN",
            winner_id=winner_user.id if hasattr(winner_user, 'id') else int(winner_user),
            round_data=result_summary,
            settled_by=validated_by,
            raise_if_settled=True
        )
        return session, result

    @classmethod
    def get_user_session_history(cls, user: User, filters: dict = None):
        """
        Requirement 8: Maintain game participation history.
        Retrieves all past sessions played by the user.
        """
        filters = filters or {}
        qs = GameParticipant.objects.filter(user=user).select_related(
            'session',
            'session__game_room',
            'session__game_room__game',
            'session__result'
        ).order_by('-joined_at')

        status_filter = filters.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter.upper())

        is_winner = filters.get('is_winner')
        if is_winner is not None:
            if str(is_winner).lower() in ['true', '1']:
                qs = qs.filter(is_winner=True)
            elif str(is_winner).lower() in ['false', '0']:
                qs = qs.filter(is_winner=False)

        return qs

    @classmethod
    def get_room_session_history(cls, room_identifier):
        """
        Requirement 10: Support multiple sessions for the same room over time.
        Retrieves all historical sessions hosted in this room.
        """
        from apps.rooms.services import AdminGameRoomService
        room = AdminGameRoomService.resolve_game_room(room_identifier)
        return room.sessions.select_related('result', 'result__winner').prefetch_related('participants__user').order_by('session_number')
