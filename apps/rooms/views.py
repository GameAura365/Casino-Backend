"""
Views for Room Management domain.
Supports creating, joining, leaving, cancelling, and starting game rooms,
as well as matchmaking lobby listings.
"""
import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import permissions, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdminRole, IsAdminOrManagerRole
from apps.wallets.services import InsufficientBalanceException

from .exceptions import RoomException
from .models import GameRoom, Room, RoomBotConfiguration, RoomPlayer
from .serializers import (
    AdminGameRoomCreateSerializer,
    AdminGameRoomToggleStatusSerializer,
    AdminGameRoomUpdateSerializer,
    GameRoomDetailSerializer,
    GameRoomListSerializer,
    RoomCancelSerializer,
    RoomCreateSerializer,
    RoomDetailSerializer,
    RoomJoinSerializer,
    RoomListSerializer,
    RoomParticipantSerializer,
    RoomPlayerSerializer,
    UserAvailableGameSerializer,
    UserGameRoomDetailSerializer,
    UserGameRoomListSerializer,
    UserJoinGameRoomSerializer,
    UserRoomHistorySerializer,
    UserRoomPlayerSerializer,
)
logger = logging.getLogger(__name__)


def _safe_exception_message(exc, fallback: str) -> str:
    """Return user-safe validation text, never raw internal exception details."""
    if isinstance(exc, DjangoValidationError):
        if hasattr(exc, 'message_dict'):
            parts = []
            for value in exc.message_dict.values():
                if isinstance(value, (list, tuple)) and value:
                    parts.append(str(value[0]))
                elif value:
                    parts.append(str(value))
            if parts:
                return "; ".join(parts)
        messages = getattr(exc, 'messages', None)
        if messages:
            return "; ".join(str(m) for m in messages)
        return fallback
    detail = getattr(exc, 'detail', None)
    if detail:
        return str(detail)
    return fallback


from .services import (
    AdminGameRoomService,
    AdminMatchRoomService,
    AdminBannerService,
    HeroBannerService,
    RoomService,
    UserGameRoomService,
)


def standard_response(success=True, message="", data=None, errors=None, status_code=status.HTTP_200_OK):
    payload = {
        "success": success,
        "message": message,
    }
    if data is not None:
        payload["data"] = data
    if errors is not None:
        payload["errors"] = errors
    return Response(payload, status=status_code)


class StandardResultsSetPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100


class RoomListCreateView(APIView):
    """
    GET: List active waiting rooms in the public game lobby with filters.
    POST: Create a new game room, lock host entry stake, and assign Seat 1.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        rooms = RoomService.list_rooms(filters=request.query_params)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(rooms, request)

        serializer = RoomListSerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        serializer = RoomCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Validation failed for room creation.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        try:
            room = RoomService.create_room(
                user=request.user,
                **serializer.validated_data
            )
            fresh_room = RoomService.resolve_room(room.id)
            data = RoomDetailSerializer(fresh_room, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"Game room '{room.name}' ({room.room_code}) created successfully.",
                data=data,
                status_code=status.HTTP_201_CREATED
            )
        except (RoomException, InsufficientBalanceException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to create room.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )
        except Exception as e:
            return standard_response(
                success=False,
                message="An unexpected error occurred while creating room.",
                errors={"detail": str(e)},
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class RoomDetailView(APIView):
    """
    GET: Retrieve complete game room details, table seats, participants, and rules by ID or room code.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, room_id_or_code):
        try:
            room = RoomService.resolve_room(room_id_or_code)
            data = RoomDetailSerializer(room, context={'request': request}).data
            return standard_response(
                success=True,
                message="Room details retrieved successfully.",
                data=data
            )
        except RoomException as e:
            return standard_response(
                success=False,
                message=str(e.detail),
                errors={"detail": str(e.detail)},
                status_code=e.status_code
            )

class RoomJoinView(APIView):
    """
    POST: Join an active WAITING game room.
    Verifies user coin balance, locks table stake, and assigns the next open seat.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, room_id_or_code):
        serializer = RoomJoinSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Invalid parameters for joining room.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        password = serializer.validated_data.get('password', '')

        try:
            room, participant = RoomService.join_room(
                user=request.user,
                room_identifier=room_id_or_code,
                password=password
            )
            fresh_room = RoomService.resolve_room(room.id)
            data = RoomDetailSerializer(fresh_room, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"Joined room {room.room_code} successfully at Seat {participant.seat_number}.",
                data=data
            )
        except (RoomException, InsufficientBalanceException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to join room.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )


class RoomLeaveView(APIView):
    """
    POST: Leave a WAITING room.
    Refunds user's locked entry stake and frees their seat.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, room_id_or_code):
        try:
            room = RoomService.leave_room(
                user=request.user,
                room_identifier=room_id_or_code
            )
            fresh_room = RoomService.resolve_room(room.id)
            data = RoomDetailSerializer(fresh_room, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"You have left room {room.room_code}. Your entry stake has been refunded.",
                data=data
            )
        except (RoomException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to leave room.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )


class RoomCancelView(APIView):
    """
    POST: Cancel a WAITING room.
    Allowed only for the room host or platform administrators.
    Refunds all active players their locked entry stakes.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, room_id_or_code):
        serializer = RoomCancelSerializer(data=request.data)
        serializer.is_valid()
        reason = serializer.validated_data.get('reason', '')

        try:
            room = RoomService.cancel_room(
                user=request.user,
                room_identifier=room_id_or_code,
                reason=reason
            )
            fresh_room = RoomService.resolve_room(room.id)
            data = RoomDetailSerializer(fresh_room, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"Room {room.room_code} was successfully cancelled and all stakes refunded.",
                data=data
            )
        except (RoomException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to cancel room.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )


class RoomReadyToggleView(APIView):
    """
    POST: Toggle player readiness flag within a WAITING room.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, room_id_or_code):
        try:
            participant = RoomService.toggle_ready(
                user=request.user,
                room_identifier=room_id_or_code
            )
            data = RoomParticipantSerializer(participant).data
            status_text = "READY" if participant.is_ready else "NOT READY"
            return standard_response(
                success=True,
                message=f"Player status set to {status_text}.",
                data=data
            )
        except (RoomException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to toggle ready status.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )


class RoomStartView(APIView):
    """
    POST: Start the match in a WAITING room.
    Allowed only for the room host or platform administrators.
    Verifies minimum player count, transitions room to IN_PROGRESS, and initializes GameSession.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, room_id_or_code):
        try:
            room, session = RoomService.start_game(
                user=request.user,
                room_identifier=room_id_or_code
            )
            room_data = RoomDetailSerializer(room, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"Game match started in room {room.room_code}!",
                data={
                    "room": room_data,
                    "session_id": session.id,
                    "session_status": session.status,
                }
            )
        except (RoomException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to start match.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )


# ============================================================================
# Admin GameRoom Management Views (Guarded by IsAdminRole)
# ============================================================================

class AdminGameRoomListCreateView(APIView):
    """
    1. Admin creates multiple rooms for each game.
    View all rooms with pagination and filters (accessible to Admin and Casino Manager).
    """
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        rooms = AdminGameRoomService.list_game_rooms(filters=request.query_params)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(rooms, request)
        serializer = GameRoomListSerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        serializer = AdminGameRoomCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Validation failed for room creation.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        try:
            room = AdminGameRoomService.create_game_room(
                admin_user=request.user,
                **serializer.validated_data
            )
            data = GameRoomDetailSerializer(room, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"Game room '{room.name}' ({room.room_code}) created successfully.",
                data=data,
                status_code=status.HTTP_201_CREATED
            )
        except (RoomException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to create room.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )
        except Exception as e:
            return standard_response(
                success=False,
                message="An unexpected error occurred while creating room.",
                errors={"detail": str(e)},
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class AdminGameRoomDetailView(APIView):
    """
    Select room and update configurations.
    9. Update room configurations (accessible to Admin and Casino Manager).
    """
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request, room_id_or_code):
        try:
            room = AdminGameRoomService.resolve_game_room(room_id_or_code)
            data = GameRoomDetailSerializer(room, context={'request': request}).data
            return standard_response(
                success=True,
                message="Room configuration retrieved successfully.",
                data=data
            )
        except RoomException as e:
            return standard_response(
                success=False,
                message=str(e.detail),
                errors={"detail": str(e.detail)},
                status_code=e.status_code
            )

    def patch(self, request, room_id_or_code):
        serializer = AdminGameRoomUpdateSerializer(data=request.data, partial=True)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Validation failed for room update.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        try:
            room = AdminGameRoomService.update_game_room(
                admin_user=request.user,
                room_identifier=room_id_or_code,
                **serializer.validated_data
            )
            data = GameRoomDetailSerializer(room, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"Game room '{room.name}' updated successfully.",
                data=data
            )
        except (RoomException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to update room.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )

    def put(self, request, room_id_or_code):
        return self.patch(request, room_id_or_code)


class AdminGameRoomToggleStatusView(APIView):
    """
    8. Activate or deactivate rooms (accessible to Admin and Casino Manager).
    """
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request, room_id_or_code):
        serializer = AdminGameRoomToggleStatusSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Invalid parameters for status toggle.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        try:
            room = AdminGameRoomService.toggle_game_room_status(
                admin_user=request.user,
                room_identifier=room_id_or_code,
                status=serializer.validated_data.get('status'),
                is_active=serializer.validated_data.get('is_active')
            )
            data = GameRoomDetailSerializer(room, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"Room status updated to {room.status} (is_active={room.is_active}).",
                data=data
            )
        except (RoomException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to toggle status.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )


class AdminGameRoomPlayersView(APIView):
    """
    10. View players currently in rooms.
    """
    permission_classes = [IsAdminRole]

    def get(self, request, room_id_or_code):
        try:
            room = AdminGameRoomService.resolve_game_room(room_id_or_code)
            players = AdminGameRoomService.get_room_players(room)
            data = RoomPlayerSerializer(players, many=True, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"Retrieved {len(data)} players currently seated in room '{room.name}'.",
                data={
                    "room_code": room.room_code,
                    "room_name": room.name,
                    "max_players": room.max_players,
                    "current_player_count": room.current_players_count,
                    "available_seats": room.available_seats,
                    "players": data
                }
            )
        except RoomException as e:
            return standard_response(
                success=False,
                message=str(e.detail),
                errors={"detail": str(e.detail)},
                status_code=e.status_code
            )

class AdminGameRoomPlayerRemoveView(APIView):
    """
    Remove a player or bot from a room seat.
    """
    permission_classes = [IsAdminRole]

    def post(self, request, room_id_or_code, player_id):
        try:
            player = AdminGameRoomService.remove_player_from_room(room_id_or_code, player_id)
            return standard_response(
                success=True,
                message=f"Removed {player.display_name} from room seat {player.seat_number}."
            )
        except (RoomException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to remove player.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )


# ============================================================================
# Public / Player Lobby GameRoom Views
# ============================================================================

class PublicGameRoomListView(APIView):
    """
    Public listing of active platform GameRooms for player lobby.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        filters = dict(request.query_params)
        filters['is_active'] = True
        filters['status'] = 'ACTIVE'
        filters['active_games_only'] = True
        rooms = AdminGameRoomService.list_game_rooms(filters=filters)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(rooms, request)
        serializer = GameRoomListSerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)


class PublicGameRoomDetailView(APIView):
    """
    Public details of an active GameRoom.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, room_id_or_code):
        try:
            room = AdminGameRoomService.resolve_game_room(room_id_or_code)
            data = GameRoomDetailSerializer(room, context={'request': request}).data
            return standard_response(
                success=True,
                message="Game table details retrieved successfully.",
                data=data
            )
        except RoomException as e:
            return standard_response(
                success=False,
                message=str(e.detail),
                errors={"detail": str(e.detail)},
                status_code=e.status_code
            )


# ============================================================================
# User Game Room Module Views
# ============================================================================

class UserAvailableGamesView(APIView):
    """
    1. User views available games.
    GET /api/rooms/user/games/
    Returns all active games available to play along with open room counts.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        games = UserGameRoomService.get_available_games()
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(games, request)
        serializer = UserAvailableGameSerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)


class UserAvailableRoomsView(APIView):
    """
    2 & 3. User selects a game -> Backend returns available rooms.
    GET /api/rooms/user/games/<game_id_or_slug>/rooms/
    Returns open waiting tables for the chosen game.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, game_id_or_slug):
        try:
            min_coins = request.query_params.get('min_coins')
            max_coins = request.query_params.get('max_coins')
            search = request.query_params.get('search')

            rooms = UserGameRoomService.get_available_rooms_for_game(
                game_identifier=game_id_or_slug,
                min_coins=min_coins,
                max_coins=max_coins,
                search=search
            )
            paginator = StandardResultsSetPagination()
            page = paginator.paginate_queryset(rooms, request)
            serializer = UserGameRoomListSerializer(page, many=True, context={'request': request})
            return paginator.get_paginated_response(serializer.data)
        except (RoomException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to retrieve available rooms.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )


class UserGameRoomDetailView(APIView):
    """
    4. User selects a room.
    GET /api/rooms/user/rooms/<room_id_or_code>/
    Returns complete room details, capacity, stake boundaries, and seated players.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, room_id_or_code):
        try:
            room = UserGameRoomService.resolve_game_room(room_id_or_code)
            data = UserGameRoomDetailSerializer(room, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"Details for room '{room.name}' retrieved successfully.",
                data=data
            )
        except RoomException as e:
            return standard_response(
                success=False,
                message=str(e.detail),
                errors={"detail": str(e.detail)},
                status_code=e.status_code
            )


class UserJoinGameRoomView(APIView):
    """
    5-9. User enters coins to play & backend joins room.
    POST /api/rooms/user/rooms/<room_id_or_code>/join/
    Payload: {"entry_coins": "100.00"}
    Validates balance, checks capacity, locks entry coins, and creates RoomPlayer participation record.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, room_id_or_code):
        serializer = UserJoinGameRoomSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Invalid parameters for joining game room.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        entry_coins = serializer.validated_data['entry_coins']

        try:
            room, player = UserGameRoomService.join_game_room(
                user=request.user,
                room_identifier=room_id_or_code,
                entry_coins=entry_coins
            )
            player_data = UserRoomPlayerSerializer(player, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"Successfully joined room '{room.name}' at Seat {player.seat_number}. {entry_coins} coins locked.",
                data={
                    "room_code": room.room_code,
                    "room_name": room.name,
                    "game_title": room.game.title,
                    "participation": player_data
                },
                status_code=status.HTTP_201_CREATED
            )
        except InsufficientBalanceException as e:
            err_data = getattr(e, 'detail', str(e))
            return standard_response(
                success=False,
                message="Insufficient available coin balance to join room.",
                errors=err_data if isinstance(err_data, dict) else {"detail": str(err_data)},
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except (RoomException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to join game room.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )
        except Exception as e:
            return standard_response(
                success=False,
                message="An unexpected error occurred while joining room.",
                errors={"detail": str(e)},
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class UserLeaveGameRoomView(APIView):
    """
    10 & 11. User leaves before game starts -> locked coins released.
    POST /api/rooms/user/rooms/<room_id_or_code>/leave/
    Releases eligible locked coins back to user available wallet and updates participation status to LEFT.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, room_id_or_code):
        try:
            room, player = UserGameRoomService.leave_game_room(
                user=request.user,
                room_identifier=room_id_or_code
            )
            player_data = UserRoomPlayerSerializer(player, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"Successfully left room '{room.name}'. Your stake of {player.coins_refunded} coins has been refunded to your wallet.",
                data={
                    "room_code": room.room_code,
                    "room_name": room.name,
                    "coins_refunded": str(player.coins_refunded),
                    "participation": player_data
                }
            )
        except (RoomException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to leave game room.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )


class UserStartGameRoomView(APIView):
    """
    12. When the game starts, participation becomes active.
    POST /api/rooms/user/rooms/<room_id_or_code>/start/
    Transitions room match status to PLAYING and seated participants to ACTIVE.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, room_id_or_code):
        try:
            room, seated_players = UserGameRoomService.start_game(
                user=request.user,
                room_identifier=room_id_or_code
            )
            players_data = UserRoomPlayerSerializer(seated_players, many=True, context={'request': request}).data
            return standard_response(
                success=True,
                message=f"Game match in room '{room.name}' has started with {len(seated_players)} active players.",
                data={
                    "room_code": room.room_code,
                    "room_name": room.name,
                    "match_status": room.match_status,
                    "active_players_count": len(seated_players),
                    "players": players_data
                }
            )
        except (RoomException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to start room match.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST)
            )


class UserRoomHistoryView(APIView):
    """
    Maintain complete room history.
    GET /api/rooms/user/history/
    Returns all historical room participations for the logged-in user.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        history_qs = UserGameRoomService.get_user_room_history(
            user=request.user,
            filters=request.query_params
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(history_qs, request)
        serializer = UserRoomHistorySerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)


class UserCurrentActiveRoomView(APIView):
    """
    GET /api/rooms/user/active/
    Returns currently seated room and seat details if user is in an active/waiting room.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        active_player = UserGameRoomService.get_user_active_room(request.user)
        if not active_player:
            return standard_response(
                success=True,
                message="User is not currently seated in any room.",
                data={"active_room": None}
            )

        data = UserRoomPlayerSerializer(active_player, context={'request': request}).data
        return standard_response(
            success=True,
            message=f"User is seated in room '{active_player.room.name}' at Seat {active_player.seat_number}.",
            data={"active_room": data}
        )


# ============================================================================
# Admin Match / Room Management & Hero Section Views
# ============================================================================

class AdminMatchRoomListCreateView(APIView):
    """
    Admin endpoints for managing and creating platform match rooms.
    GET /api/rooms/admin/matches/ -> list match rooms
    POST /api/rooms/admin/matches/ -> create match room
    """
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        search = request.query_params.get('search', '')
        game_filter = request.query_params.get('game', '') or request.query_params.get('gameTitle', '')
        rooms = AdminMatchRoomService.list_matches(search=search, game_filter=game_filter)
        data = [AdminMatchRoomService.format_match_dto(r) for r in rooms]
        return standard_response(
            success=True,
            message="Rooms retrieved successfully.",
            data=data,
            status_code=status.HTTP_200_OK
        )

    def post(self, request):
        try:
            admin_user = request.user if request.user and request.user.is_authenticated else None
            room = AdminMatchRoomService.create_match(admin_user=admin_user, data=request.data)
            data = AdminMatchRoomService.format_match_dto(room)
            return standard_response(
                success=True,
                message=f"Room for '{room.game.title}' successfully created and scheduled!",
                data=data,
                status_code=status.HTTP_201_CREATED
            )
        except Exception as e:
            logger.exception("Admin match room creation failed")
            return standard_response(
                success=False,
                message=_safe_exception_message(e, "Room could not be created."),
                errors={"detail": _safe_exception_message(e, "Room could not be created.")},
                status_code=status.HTTP_400_BAD_REQUEST
            )


class AdminMatchRoomActionView(APIView):
    """
    Admin action endpoints for room simulate-join, reset, and delete.
    POST /api/rooms/admin/matches/<room_id>/simulate-join/
    POST /api/rooms/admin/matches/<room_id>/reset-joined/
    DELETE /api/rooms/admin/matches/<room_id>/
    """
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request, room_id, action=None):
        action = action or request.data.get('action') or request.query_params.get('action')
        try:
            if action in ['simulate-join', 'simulate_join', 'increment', 'join']:
                room = AdminMatchRoomService.simulate_join(room_id)
            elif action in ['reset-joined', 'reset_joined', 'reset']:
                room = AdminMatchRoomService.reset_joined(room_id)
            else:
                room = AdminMatchRoomService.resolve_room(room_id)

            data = AdminMatchRoomService.format_match_dto(room)
            return standard_response(
                success=True,
                message="Room updated successfully.",
                data=data,
                status_code=status.HTTP_200_OK
            )
        except Exception as e:
            logger.exception("Admin match room action failed")
            return standard_response(
                success=False,
                message=_safe_exception_message(e, "Room operation failed."),
                errors={"detail": _safe_exception_message(e, "Room operation failed.")},
                status_code=status.HTTP_400_BAD_REQUEST
            )

    def delete(self, request, room_id, action=None):
        try:
            AdminMatchRoomService.delete_room(room_id)
            return standard_response(
                success=True,
                message=f"Room '{room_id}' deleted successfully.",
                status_code=status.HTTP_200_OK
            )
        except Exception as e:
            logger.exception("Admin match room delete failed")
            return standard_response(
                success=False,
                message=_safe_exception_message(e, "Room could not be deleted."),
                errors={"detail": _safe_exception_message(e, "Room could not be deleted.")},
                status_code=status.HTTP_400_BAD_REQUEST
            )


class PublicHeroBannersView(APIView):
    """
    Public endpoint providing hero section banners for the user portal.
    GET /api/rooms/hero-banners/
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        banners = HeroBannerService.get_hero_banners()
        return standard_response(
            success=True,
            message="Hero banners retrieved successfully.",
            data={
                "banners": banners,
                "count": len(banners)
            },
            status_code=status.HTTP_200_OK
        )


class AdminBannerListCreateView(APIView):
    """
    Admin endpoints for managing platform hero slider banners (CMS Banners).
    GET /api/admin/banners/ -> list banner slots
    POST /api/admin/banners/ -> add new banner slot
    """
    permission_classes = [IsAdminRole]

    def get(self, request):
        banners = AdminBannerService.list_banners()
        return standard_response(
            success=True,
            message="Banners retrieved successfully.",
            data=banners,
            status_code=status.HTTP_200_OK
        )

    def post(self, request):
        image_url = request.data.get('imageUrl') or request.data.get('image_url') or ""
        title = request.data.get('title') or ""
        link_url = request.data.get('linkUrl') or request.data.get('link_url') or "/casino"
        tag = request.data.get('tag') or "OFFICIAL"

        if not image_url:
            return standard_response(
                success=False,
                message="Banner image URL or Base64 data is required.",
                status_code=status.HTTP_400_BAD_REQUEST
            )

        banners = AdminBannerService.add_banner(
            image_url=image_url,
            title=title,
            link_url=link_url,
            tag=tag
        )
        return standard_response(
            success=True,
            message="Banner added successfully.",
            data=banners,
            status_code=status.HTTP_201_CREATED
        )


class AdminBannerDetailView(APIView):
    """
    Admin endpoints for updating and removing banner slots.
    PUT /api/admin/banners/<slot_id>/ -> update slot
    POST /api/admin/banners/<slot_id>/ -> update slot alias
    DELETE /api/admin/banners/<slot_id>/ -> remove slot
    """
    permission_classes = [IsAdminRole]

    def put(self, request, slot_id):
        return self._handle_update(request, slot_id)

    def post(self, request, slot_id):
        return self._handle_update(request, slot_id)

    def _handle_update(self, request, slot_id):
        image_url = request.data.get('imageUrl') or request.data.get('image_url') or ""
        title = request.data.get('title')
        link_url = request.data.get('linkUrl') or request.data.get('link_url')

        if not image_url:
            return standard_response(
                success=False,
                message="Banner image URL is required.",
                status_code=status.HTTP_400_BAD_REQUEST
            )

        try:
            banners = AdminBannerService.update_banner(
                slot_identifier=slot_id,
                image_url=image_url,
                title=title,
                link_url=link_url
            )
            return standard_response(
                success=True,
                message="Banner slot updated successfully.",
                data=banners,
                status_code=status.HTTP_200_OK
            )
        except Exception as e:
            logger.exception("Admin banner update failed")
            return standard_response(
                success=False,
                message=_safe_exception_message(e, "Banner could not be updated."),
                status_code=status.HTTP_400_BAD_REQUEST
            )


        return standard_response(
            success=True,
            message=msg,
            data={
                "can_open": True,
                "room": dto,
            },
            status_code=status.HTTP_200_OK,
        )

    def delete(self, request, slot_id):
        try:
            banners = AdminBannerService.remove_banner(slot_id)
            return standard_response(
                success=True,
                message="Banner slot removed successfully.",
                data=banners,
                status_code=status.HTTP_200_OK
            )
        except Exception as e:
            logger.exception("Admin banner delete failed")
            return standard_response(
                success=False,
                message=_safe_exception_message(e, "Banner could not be removed."),
                status_code=status.HTTP_400_BAD_REQUEST
            )


class PublicScheduledRoomListView(APIView):
    """
    GET /api/rooms/scheduled/
    Lists Admin-created scheduled rooms for the User Panel with live open-time status.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        rooms = AdminMatchRoomService.list_matches(active_only_games=True)
        data = [AdminMatchRoomService.format_match_dto(r) for r in rooms]
        return standard_response(
            success=True,
            message="Scheduled rooms retrieved successfully.",
            data={"rooms": data, "count": len(data)},
            status_code=status.HTTP_200_OK,
        )


class PublicScheduledRoomOpenCheckView(APIView):
    """
    GET /api/rooms/scheduled/<room_id>/open/
    Checks whether the current server time matches/exceeds the Admin's scheduled time.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request, room_id: str):
        try:
            room = AdminMatchRoomService.resolve_room(room_id)
        except Exception:
            return standard_response(
                success=False,
                message="Scheduled room not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        if not room.is_active or room.status != GameRoom.Status.ACTIVE or not room.game.is_active or room.game.status != 'ACTIVE':
            return standard_response(
                success=False,
                message=f"'{room.game.title}' or room '{room.name}' is currently disabled by the Casino Manager.",
                data={"can_open": False, "room": AdminMatchRoomService.format_match_dto(room)},
                status_code=status.HTTP_403_FORBIDDEN,
            )

        is_open, scheduled_dt, msg = AdminMatchRoomService.check_room_open_time(room)
        dto = AdminMatchRoomService.format_match_dto(room)
        if not is_open:
            return standard_response(
                success=False,
                message=msg,
                data={
                    "can_open": False,
                    "room": dto,
                    "scheduled_time": scheduled_dt.isoformat() if scheduled_dt else None,
                },
                status_code=status.HTTP_403_FORBIDDEN,
            )

        return standard_response(
            success=True,
            message=msg,
            data={
                "can_open": True,
                "room": dto,
            },
            status_code=status.HTTP_200_OK,
        )




