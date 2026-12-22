"""
Rummy Gameplay Views:
- POST /api/game/start
- POST /api/game/draw-card
- POST /api/game/discard-card
- POST /api/game/declare
- POST /api/game/drop
- POST /api/game/next
- GET  /api/game/status
- GET  /api/game/result
"""
from rest_framework import status
from rest_framework.response import Response
from apps.games.rummy.exceptions import InvalidGameStateError
from apps.games.rummy.serializers import (
    DeclareGameSerializer,
    DiscardCardSerializer,
    DrawCardSerializer,
    DropGameSerializer,
    StartGameSerializer,
    StartNextGameSerializer,
)
from apps.games.rummy.services import RummyGameService, RummyPatternService
from .base import RummyBaseAPIView


class RummyStartGameView(RummyBaseAPIView):
    """POST /api/game/start"""

    def post(self, request):
        serializer = StartGameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = RummyGameService.start_game(
            user=request.user,
            game_id=serializer.validated_data.get('game_id'),
            room_id=serializer.validated_data.get('room_id'),
        )
        return Response({'success': True, 'data': data}, status=status.HTTP_200_OK)


class RummyStartNextGameView(RummyBaseAPIView):
    """POST /api/game/next - Start next game in session"""

    def post(self, request):
        serializer = StartNextGameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = RummyGameService.start_next_game(
            user=request.user,
            room_id=serializer.validated_data['room_id'],
        )
        return Response({'success': True, 'data': data}, status=status.HTTP_200_OK)


class RummyDrawCardView(RummyBaseAPIView):
    """POST /api/game/draw-card"""

    def post(self, request):
        serializer = DrawCardSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = RummyGameService.draw_card(
            user=request.user,
            game_id=serializer.validated_data['game_id'],
            source=serializer.validated_data['source'],
        )
        return Response({'success': True, 'data': data}, status=status.HTTP_200_OK)


class RummyDiscardCardView(RummyBaseAPIView):
    """POST /api/game/discard-card"""

    def post(self, request):
        serializer = DiscardCardSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = RummyGameService.discard_card(
            user=request.user,
            game_id=serializer.validated_data['game_id'],
            card=serializer.validated_data['card'],
        )
        return Response({'success': True, 'data': data}, status=status.HTTP_200_OK)


class RummyDeclareGameView(RummyBaseAPIView):
    """POST /api/game/declare"""

    def post(self, request):
        serializer = DeclareGameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = RummyGameService.declare_game(
            user=request.user,
            game_id=serializer.validated_data['game_id'],
            groups=serializer.validated_data.get('groups'),
            discard_card=serializer.validated_data.get('discard_card'),
        )
        return Response({'success': True, 'data': data}, status=status.HTTP_200_OK)


class RummyCheckDeclareView(RummyBaseAPIView):
    """POST /api/game/check-declare - Non-mutating 13-card declaration validation check."""

    def post(self, request):
        serializer = DeclareGameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = RummyGameService.check_declaration(
            user=request.user,
            game_id=serializer.validated_data['game_id'],
            groups=serializer.validated_data.get('groups'),
            discard_card=serializer.validated_data.get('discard_card'),
        )
        return Response({'success': True, 'data': data}, status=status.HTTP_200_OK)


class RummyDropGameView(RummyBaseAPIView):
    """POST /api/game/drop"""

    def post(self, request):
        serializer = DropGameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = RummyGameService.drop_game(
            user=request.user,
            game_id=serializer.validated_data['game_id'],
        )
        return Response({'success': True, 'data': data}, status=status.HTTP_200_OK)


class RummyGameStatusView(RummyBaseAPIView):
    """GET /api/game/status?game_id=<uuid>"""

    def get(self, request):
        game_id = request.query_params.get('game_id')
        data = RummyGameService.get_status(user=request.user, game_id=game_id)
        return Response({'success': True, 'data': data}, status=status.HTTP_200_OK)


class RummyGameResultView(RummyBaseAPIView):
    """GET /api/game/result?game_id=<uuid>"""

    def get(self, request):
        game_id = request.query_params.get('game_id')
        if not game_id:
            raise InvalidGameStateError("Query parameter 'game_id' is required.")
        data = RummyGameService.get_result(game_id=game_id, user=request.user)
        return Response({'success': True, 'data': data}, status=status.HTTP_200_OK)


class RummyMatchPlanView(RummyBaseAPIView):
    """GET /api/rummy/match-plan/ - Inspect the Rummy 2-BOT-1-USER win schedule."""

    def get(self, request):
        from apps.games.rummy.repositories import RummyGameRepository

        game_id = request.query_params.get('game_id')
        if game_id:
            game = RummyGameRepository.get_session(game_id)
            plan = RummyPatternService.get_round_plan(game)
        else:
            plan = RummyPatternService.preview_next_plan()
        return Response({'success': True, 'data': plan}, status=status.HTTP_200_OK)

