"""
Admin Live Rounds & Result Declaration Views:
- GET  /api/admin/live-rounds/         -> List active rounds in their 15s Admin override window
- POST /api/admin/live-rounds/declare/ -> Admin declares winning side for a live round
"""
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView
from apps.accounts.permissions import IsAdminOrManagerRole
from apps.games.services.result_control_service import GameResultControlService
from core.exceptions import EntityNotFoundException, ValidationException
from core.utils import standard_response


class PublicLiveRoundStatusView(APIView):
    """GET /api/games/live-status/<game_type>/ - Shared betting window state for players."""
    permission_classes = [AllowAny]

    def get(self, request, game_type: str):
        from apps.games.services.live_round_service import LiveRoundService

        user = request.user if getattr(request.user, 'is_authenticated', False) else None
        snap = LiveRoundService.snapshot(game_type, user=user)
        return standard_response(
            success=True,
            message="Live round status retrieved successfully.",
            data=snap,
            status_code=status.HTTP_200_OK,
        )


class AdminLiveRoundListView(APIView):
    """GET /api/admin/live-rounds/"""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        rounds = GameResultControlService.list_live_rounds()
        return standard_response(
            success=True,
            message="Live rounds retrieved successfully.",
            data={"rounds": rounds, "count": len(rounds)},
            status_code=status.HTTP_200_OK,
        )


class AdminLiveRoundDeclareView(APIView):
    """POST /api/admin/live-rounds/declare/"""
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request):
        game_type = request.data.get('game_type', '')
        round_id = request.data.get('round_id', '')
        winning_side = request.data.get('winning_side') or request.data.get('result', '')

        if not game_type or not round_id or not winning_side:
            return standard_response(
                success=False,
                message="game_type, round_id, and winning_side are required.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        try:
            gt_norm = str(game_type).strip().upper().replace('-', '_')
            if gt_norm in ('DRAGON_TIGER', 'DRAGONTIGER', 'DT'):
                from apps.games.dragon_tiger.models import DragonTigerRound
                from apps.games.dragon_tiger.services import DragonTigerSyncService
                from apps.games.services.live_round_service import LiveRoundService

                dt_round = (
                    DragonTigerRound.objects.filter(id=int(round_id)).first()
                    if str(round_id).isdigit()
                    else None
                )
                if dt_round and dt_round.live_round_id is None and dt_round.deal_now_started_at is not None:
                    snapshot = DragonTigerSyncService.declare_result(
                        admin_user=request.user,
                        room_id=dt_round.room_id,
                        round_id=dt_round.id,
                        winning_side=winning_side,
                    )
                    return standard_response(
                        success=True,
                        message=f"Result '{snapshot['declared_result']}' set for DRAGON_TIGER #{snapshot['round_id']}.",
                        data={
                            "game_type": "DRAGON_TIGER",
                            "round_id": str(snapshot['round_id']),
                            "admin_result": snapshot['declared_result'],
                            "status": "DECLARED",
                            **snapshot,
                        },
                        status_code=status.HTTP_200_OK,
                    )

                lr = LiveRoundService.declare('DRAGON_TIGER', round_id, winning_side, manager_user=request.user)
                return standard_response(
                    success=True,
                    message=f"Result '{lr.winning_side}' set for DRAGON_TIGER #{lr.round_id}.",
                    data={
                        "game_type": "DRAGON_TIGER",
                        "round_id": lr.round_id,
                        "admin_result": lr.winning_side,
                        "status": "DECLARED",
                        "outcome_source": lr.outcome_source,
                    },
                    status_code=status.HTTP_200_OK,
                )

            obj = GameResultControlService.admin_declare_result(
                admin_user=request.user,
                game_type=game_type,
                round_id=round_id,
                winning_side=winning_side,
            )
            return standard_response(
                success=True,
                message=f"Result '{obj.admin_result}' set for {obj.game_type} #{obj.round_id}.",
                data={
                    "game_type": obj.game_type,
                    "round_id": obj.round_id,
                    "admin_result": obj.admin_result,
                    "status": obj.status,
                },
                status_code=status.HTTP_200_OK,
            )
        except (ValueError, ValidationException, EntityNotFoundException) as exc:
            msg = getattr(exc, 'message', None) or str(exc)
            return standard_response(
                success=False,
                message=msg,
                status_code=status.HTTP_400_BAD_REQUEST,
            )

