"""
Admin Live Rounds & Result Declaration Views:
- GET  /api/admin/live-rounds/         -> List active rounds in their 15s Admin override window
- POST /api/admin/live-rounds/declare/ -> Admin declares winning side for a live round
"""
from rest_framework import status
from rest_framework.views import APIView
from apps.accounts.permissions import IsAdminOrManagerRole
from apps.games.services.result_control_service import GameResultControlService
from core.exceptions import EntityNotFoundException, ValidationException
from core.utils import standard_response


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
            if gt_norm in ('DRAGON_TIGER', 'DRAGONTIGER', 'DT') and str(round_id).isdigit():
                from apps.games.dragon_tiger.models import DragonTigerRound
                from apps.games.dragon_tiger.services import DragonTigerSyncService
                dt_round = DragonTigerRound.objects.filter(id=int(round_id)).first()
                if dt_round and dt_round.deal_now_started_at is not None:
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

