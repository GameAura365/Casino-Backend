"""
Views for Game Session Management domain.
All game session operations are strictly controlled and validated by the backend.
"""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import permissions, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import GameSession
from .serializers import (
    CancelGameSessionSerializer,
    CompleteGameSessionSerializer,
    CreateGameSessionSerializer,
    DisconnectPlayerSerializer,
    EngineSettleGameSessionSerializer,
    GameParticipantSerializer,
    GameResultSerializer,
    GameSessionDetailSerializer,
    GameSessionSerializer,
    ReconnectPlayerSerializer,
    UserGameHistorySerializer,
)
from .services import GameSessionService
from .settlement_service import (
    AlreadySettledException,
    CoinSettlementService,
    InvalidSettlementDataException,
)
from apps.accounts.permissions import IsAdminOrManagerRole

User = get_user_model()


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


class CreateGameSessionView(APIView):
    """
    1. Create game sessions when rooms are ready.
    POST /api/game-sessions/create/
    Payload: {"room": "GR-XXXXXX"}
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = CreateGameSessionSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Invalid parameters for session creation.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        room_identifier = serializer.validated_data['room']

        try:
            session = GameSessionService.create_session_for_room(
                room_identifier=room_identifier,
                created_by=request.user
            )
            data = GameSessionDetailSerializer(session).data
            return standard_response(
                success=True,
                message=f"Game session {session.session_code} (Session #{session.session_number}) started with {session.participant_count} players.",
                data=data,
                status_code=status.HTTP_201_CREATED
            )
        except DjangoValidationError as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to create game session.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return standard_response(
                success=False,
                message="An unexpected error occurred while launching session.",
                errors={"detail": str(e)},
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class ActiveGameSessionListView(APIView):
    """
    5. Track session status & list ongoing active sessions.
    GET /api/game-sessions/active/
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        sessions = GameSession.objects.filter(
            status__in=[GameSession.Status.PLAYING, GameSession.Status.DISRUPTED]
        ).select_related('game_room', 'game_room__game', 'result').prefetch_related('participants__user').order_by('-started_at')

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(sessions, request)
        serializer = GameSessionSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class GameSessionDetailView(APIView):
    """
    4 & 5. Inspect session details, participants, pot, timestamps, and outcome.
    GET /api/game-sessions/<session_code_or_id>/
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, session_code_or_id):
        try:
            session = GameSessionService.resolve_session(session_code_or_id)
            data = GameSessionDetailSerializer(session).data
            return standard_response(
                success=True,
                message=f"Session {session.session_code} details retrieved successfully.",
                data=data
            )
        except DjangoValidationError as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to retrieve session.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=status.HTTP_404_NOT_FOUND
            )


class DisconnectPlayerView(APIView):
    """
    6. Handle player disconnections.
    POST /api/game-sessions/<session_code_or_id>/disconnect/
    Payload: {"user_id": 4, "reason": "Network lost"} (user_id optional, defaults to request.user)
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, session_code_or_id):
        serializer = DisconnectPlayerSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Invalid parameters for disconnection.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        user_id = serializer.validated_data.get('user_id')
        reason = serializer.validated_data.get('reason', 'Connection lost')

        if user_id:
            try:
                target_user = User.objects.get(id=user_id)
            except User.DoesNotExist:
                return standard_response(
                    success=False,
                    message=f"User with ID {user_id} does not exist.",
                    status_code=status.HTTP_404_NOT_FOUND
                )
        else:
            target_user = request.user

        try:
            participant = GameSessionService.handle_player_disconnection(
                session_identifier=session_code_or_id,
                user=target_user,
                reason=reason
            )
            data = GameParticipantSerializer(participant).data
            return standard_response(
                success=True,
                message=f"Player '{target_user.username}' marked as disconnected in session.",
                data=data
            )
        except DjangoValidationError as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to process disconnection.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=status.HTTP_400_BAD_REQUEST
            )


class ReconnectPlayerView(APIView):
    """
    Handle player reconnection.
    POST /api/game-sessions/<session_code_or_id>/reconnect/
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, session_code_or_id):
        serializer = ReconnectPlayerSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Invalid parameters for reconnection.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        user_id = serializer.validated_data.get('user_id')
        if user_id:
            try:
                target_user = User.objects.get(id=user_id)
            except User.DoesNotExist:
                return standard_response(
                    success=False,
                    message=f"User with ID {user_id} does not exist.",
                    status_code=status.HTTP_404_NOT_FOUND
                )
        else:
            target_user = request.user

        try:
            participant = GameSessionService.handle_player_reconnection(
                session_identifier=session_code_or_id,
                user=target_user
            )
            data = GameParticipantSerializer(participant).data
            return standard_response(
                success=True,
                message=f"Player '{target_user.username}' successfully reconnected to session.",
                data=data
            )
        except DjangoValidationError as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to process reconnection.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=status.HTTP_400_BAD_REQUEST
            )


class CancelGameSessionView(APIView):
    """
    7. Handle game cancellations & refund all participants.
    POST /api/game-sessions/<session_code_or_id>/cancel/
    Payload: {"reason": "Host left / technical error"}

    Cancellation refunds stakes, so it is restricted to trusted operators
    (admin / casino manager) rather than any authenticated player.
    """
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request, session_code_or_id):
        serializer = CancelGameSessionSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Invalid parameters for session cancellation.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        reason = serializer.validated_data.get('reason', 'Cancelled by system')

        try:
            session = GameSessionService.cancel_game_session(
                session_identifier=session_code_or_id,
                reason=reason,
                cancelled_by=request.user
            )
            data = GameSessionDetailSerializer(session).data
            return standard_response(
                success=True,
                message=f"Session {session.session_code} has been cancelled. Entry stakes have been refunded to all participants.",
                data=data
            )
        except DjangoValidationError as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to cancel session.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=status.HTTP_400_BAD_REQUEST
            )


class CompleteGameSessionView(APIView):
    """
    9. Validate game completion & settle prize pot.
    POST /api/game-sessions/<session_code_or_id>/complete/
    Payload: {"winner_id": 5, "result_summary": {...}}

    Settlement decides who receives the pot, so only trusted operators
    (admin / casino manager) may call it.
    """
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request, session_code_or_id):
        serializer = CompleteGameSessionSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Invalid parameters for session completion.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        winner_id = serializer.validated_data['winner_id']
        result_summary = serializer.validated_data.get('result_summary', {})

        try:
            winner_user = User.objects.get(id=winner_id)
        except User.DoesNotExist:
            return standard_response(
                success=False,
                message=f"Winner user with ID {winner_id} does not exist.",
                status_code=status.HTTP_404_NOT_FOUND
            )

        try:
            session, result = GameSessionService.complete_game_session(
                session_identifier=session_code_or_id,
                winner_user=winner_user,
                result_summary=result_summary,
                validated_by=request.user
            )
            result_data = GameResultSerializer(result).data
            session_data = GameSessionDetailSerializer(session).data
            return standard_response(
                success=True,
                message=f"Game session {session.session_code} completed successfully! Winner: {winner_user.username} (Net Payout: {result.net_payout}).",
                data={
                    "session": session_data,
                    "result": result_data
                }
            )
        except DjangoValidationError as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to complete session.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return standard_response(
                success=False,
                message="An unexpected error occurred during game completion.",
                errors={"detail": str(e)},
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class UserGameHistoryView(APIView):
    """
    8. Maintain game participation history for players.
    GET /api/game-sessions/history/
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        history_qs = GameSessionService.get_user_session_history(
            user=request.user,
            filters=request.query_params
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(history_qs, request)
        serializer = UserGameHistorySerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class RoomSessionHistoryView(APIView):
    """
    10. Support multiple sessions for the same room over time.
    GET /api/game-sessions/room/<room_code_or_id>/history/
    Lists all sessions sequentially hosted in this room (Session #1, #2, #3...).
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, room_code_or_id):
        try:
            sessions_qs = GameSessionService.get_room_session_history(room_code_or_id)
            paginator = StandardResultsSetPagination()
            page = paginator.paginate_queryset(sessions_qs, request)
            serializer = GameSessionSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)
        except DjangoValidationError as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to retrieve room history.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=status.HTTP_400_BAD_REQUEST
            )


class EngineSettleGameSessionView(APIView):
    """
    POST /api/game-sessions/<session_code_or_id>/settle/
    Trusted game engine settlement endpoint:
    - Verifies outcome_type (WIN, TIE, CANCELLED)
    - Validates winner(s) against active participants
    - Calculates pot & fee server-side (ignores client-reported coin amounts)
    - Transfers coins atomically
    - Records immutable ledger transactions
    - Generates cryptographic validation digest
    - Idempotently prevents double settlement

    Restricted to trusted operators (admin / casino manager). This endpoint
    accepts `winner_id` from the request body, so exposing it to players would
    let any player choose the winner of any session.
    """
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request, session_code_or_id):
        serializer = EngineSettleGameSessionSerializer(data=request.data)
        if not serializer.is_valid():
            return standard_response(
                success=False,
                message="Invalid settlement parameters.",
                errors=serializer.errors,
                status_code=status.HTTP_400_BAD_REQUEST
            )

        data = serializer.validated_data
        outcome_type = data.get('outcome_type', 'WIN')
        winner_id = data.get('winner_id')
        tie_winner_ids = data.get('tie_winner_ids', [])
        engine_signature = data.get('engine_signature', '')
        settlement_reference = data.get('settlement_reference', '')
        round_data = data.get('round_data', {})

        try:
            session, result, payout_breakdown = CoinSettlementService.settle_game_session(
                session_identifier=session_code_or_id,
                outcome_type=outcome_type,
                winner_id=winner_id,
                tie_winner_ids=tie_winner_ids,
                engine_signature=engine_signature,
                settlement_reference=settlement_reference,
                round_data=round_data,
                settled_by=request.user,
                raise_if_settled=True
            )
            return standard_response(
                success=True,
                message=f"Game session {session.session_code} settled successfully ({outcome_type}).",
                data={
                    "session": GameSessionDetailSerializer(session).data,
                    "result": GameResultSerializer(result).data if result else None,
                    "payout_breakdown": payout_breakdown
                },
                status_code=status.HTTP_200_OK
            )
        except AlreadySettledException as e:
            return standard_response(
                success=False,
                message=str(e),
                errors={"detail": str(e), "code": "ALREADY_SETTLED"},
                status_code=status.HTTP_409_CONFLICT
            )
        except (InvalidSettlementDataException, DjangoValidationError) as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Settlement failed validation.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return standard_response(
                success=False,
                message="Unexpected error during coin settlement.",
                errors={"detail": str(e)},
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class SettlementAuditView(APIView):
    """
    GET /api/game-sessions/<session_code_or_id>/settlement/
    Retrieves the complete audit trail and cryptographic payout breakdown for a settled session.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, session_code_or_id):
        try:
            audit_data = CoinSettlementService.get_settlement_audit(session_code_or_id)
            return standard_response(
                success=True,
                message="Settlement audit trail retrieved successfully.",
                data=audit_data,
                status_code=status.HTTP_200_OK
            )
        except DjangoValidationError as e:
            err_detail = getattr(e, 'detail', getattr(e, 'message_dict', str(e)))
            return standard_response(
                success=False,
                message=str(err_detail) if isinstance(err_detail, str) else "Failed to retrieve settlement audit.",
                errors=err_detail if not isinstance(err_detail, str) else {"detail": err_detail},
                status_code=status.HTTP_400_BAD_REQUEST
            )
