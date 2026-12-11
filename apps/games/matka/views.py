"""
REST API Views for Satta Matka (User Portal & Admin Portal).
"""
import uuid
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdminOrManagerRole
from apps.games.matka.models import MatkaBet, MatkaHoliday, MatkaMarket, MatkaRate, MatkaResult, MatkaSettlement
from apps.games.matka.services import MatkaService, REMOVED_MATKA_TYPES, ensure_default_seed
from core.utils import standard_response


class MatkaUserMarketListView(APIView):
    """GET /api/matka/markets/"""
    permission_classes = [AllowAny]

    def get(self, request):
        ensure_default_seed()
        show_all = str(request.query_params.get('all', '')).strip().lower() in ('1', 'true', 'yes')
        if show_all:
            markets = MatkaMarket.objects.filter(is_active=True).order_by('-created_at')
            data = [MatkaService.serialize_market_for_user(m) for m in markets]
        else:
            featured = MatkaService.get_today_featured_market()
            data = [MatkaService.serialize_market_for_user(featured)]
        return standard_response(data={'markets': data}, message='Matka markets retrieved successfully.')


class MatkaFeaturedMarketView(APIView):
    """GET /api/matka/featured/?days=7"""
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            days = int(request.query_params.get('days', 7))
        except (TypeError, ValueError):
            days = 7
        payload = MatkaService.get_featured_market_payload(days=days)
        return standard_response(data=payload, message='Featured Matka market retrieved successfully.')


class MatkaTodayResultView(APIView):
    """GET /api/matka/markets/<market_id>/today-result/"""
    permission_classes = [AllowAny]

    def get(self, request, market_id: str):
        ensure_default_seed()
        result = MatkaService.get_today_result_for_user(market_id)
        return standard_response(data={'result': result}, message='Today Matka result retrieved successfully.')


class MatkaMarketHistoryView(APIView):
    """GET /api/matka/markets/<market_id>/history/?days=7"""
    permission_classes = [AllowAny]

    def get(self, request, market_id: str):
        ensure_default_seed()
        try:
            days = int(request.query_params.get('days', 7))
        except (TypeError, ValueError):
            days = 7
        history = MatkaService.get_market_history_for_user(market_id, days=days)
        return standard_response(data={'history': history}, message='Matka market history retrieved successfully.')


class MatkaResultListView(APIView):
    """GET /api/matka/results/?market_id="""
    permission_classes = [AllowAny]

    def get(self, request):
        ensure_default_seed()
        qs = MatkaResult.objects.select_related('market').order_by('-declared_at')
        market_id = request.query_params.get('market_id')
        if market_id:
            qs = qs.filter(market__market_id=market_id)
        data = [MatkaService.serialize_result(r) for r in qs[:100]]
        return standard_response(data={'results': data}, message='Matka results retrieved successfully.')


class MatkaConfigListView(APIView):
    """GET /api/matka/configs/"""
    permission_classes = [AllowAny]

    def get(self, request):
        configs = MatkaService.get_rates_dict_for_user()
        return standard_response(data={'configs': configs}, message='Matka game configurations retrieved.')


class MatkaUserBetListView(APIView):
    """GET /api/matka/bets/"""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = MatkaBet.objects.filter(user=request.user).select_related('user', 'market').order_by('-created_at')[:100]
        data = [MatkaService.serialize_bet_for_user(b) for b in qs]
        return standard_response(data={'bets': data}, message='User Matka bets retrieved successfully.')


class MatkaPlaceBetView(APIView):
    """POST /api/matka/place-bet/"""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        market_id = request.data.get('marketId') or request.data.get('market_id') or ''
        game_type = request.data.get('gameType') or request.data.get('game_type') or ''
        session = request.data.get('session') or 'OPEN'
        numbers = request.data.get('numbers') or []
        amount_per_number = request.data.get('amountPerNumber') or request.data.get('amount_per_number') or 0
        idempotency_key = request.data.get('idempotencyKey') or request.data.get('idempotency_key')

        res = MatkaService.place_bet(
            user=request.user,
            market_id=market_id,
            game_type=game_type,
            session=session,
            numbers=numbers,
            amount_per_number=amount_per_number,
            idempotency_key=idempotency_key,
        )
        return standard_response(
            data=res,
            message=res['message'],
            status_code=status.HTTP_201_CREATED,
        )


class MatkaAdminMarketListCreateView(APIView):
    """GET / POST /api/matka/admin/markets/"""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        ensure_default_seed()
        featured_id = MatkaService.get_today_featured_market_id()
        featured_only = str(request.query_params.get('featured_only', '')).strip().lower() in ('1', 'true', 'yes')
        markets = list(MatkaMarket.objects.all().order_by('-created_at'))
        if featured_only:
            markets = [m for m in markets if m.market_id == featured_id]
        data = [MatkaService.serialize_market_for_admin(m, featured_market_id=featured_id) for m in markets]
        data.sort(key=lambda item: 0 if item.get('isFeaturedToday') else 1)
        return standard_response(
            data={'markets': data, 'featuredMarketId': featured_id},
            message='Admin Matka markets retrieved.',
        )

    def post(self, request):
        market = MatkaService.create_market(request.data)
        return standard_response(
            data={'market': MatkaService.serialize_market_for_admin(market)},
            message=f"Matka market '{market.name}' created successfully.",
            status_code=status.HTTP_201_CREATED,
        )


class MatkaAdminMarketDetailView(APIView):
    """GET / PATCH / PUT /api/matka/admin/markets/<market_id>/"""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request, market_id: str):
        market = MatkaService.resolve_market(market_id)
        return standard_response(
            data={'market': MatkaService.serialize_market_for_admin(market)},
            message='Admin Matka market retrieved.',
        )

    def patch(self, request, market_id: str):
        return self._update(request, market_id)

    def put(self, request, market_id: str):
        return self._update(request, market_id)

    def _update(self, request, market_id: str):
        market = MatkaService.update_market(market_id, request.data)
        return standard_response(
            data={'market': MatkaService.serialize_market_for_admin(market)},
            message=f"Market '{market.name}' updated successfully.",
        )


class MatkaAdminMarketStatusView(APIView):
    """PATCH / POST /api/matka/admin/markets/<market_id>/status/"""
    permission_classes = [IsAdminOrManagerRole]

    def patch(self, request, market_id: str):
        return self._update(request, market_id)

    def post(self, request, market_id: str):
        return self._update(request, market_id)

    def _update(self, request, market_id: str):
        live_status = request.data.get('liveStatus') or request.data.get('live_status') or request.data.get('status')
        market = MatkaService.update_market_status(market_id, live_status)
        return standard_response(
            data={'market': MatkaService.serialize_market_for_admin(market)},
            message=f"Market '{market.name}' status updated to {market.live_status}.",
        )


class MatkaAdminDeclareResultView(APIView):
    """POST /api/matka/admin/declare-result/"""
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request):
        market_id = request.data.get('marketId') or request.data.get('market_id') or ''
        open_pana = request.data.get('openPana') or request.data.get('open_pana') or ''
        close_pana = request.data.get('closePana') or request.data.get('close_pana') or ''
        stage = request.data.get('stage') or 'full'
        result_date = request.data.get('date') or request.data.get('result_date')

        res = MatkaService.declare_result(
            admin_user=request.user,
            market_id=market_id,
            open_pana=open_pana,
            close_pana=close_pana,
            stage=stage,
            result_date=result_date,
        )
        return standard_response(
            data=res,
            message=f"Result declared: {res['derivedResult']}",
        )


class MatkaAdminBetListView(APIView):
    """GET /api/matka/admin/bets/"""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        qs = MatkaBet.objects.select_related('user', 'market').order_by('-created_at')[:200]
        data = [MatkaService.serialize_bet_for_admin(b) for b in qs]
        return standard_response(data={'bets': data}, message='Admin Matka bets retrieved.')


class MatkaAdminRateListView(APIView):
    """GET /api/matka/admin/rates/"""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        ensure_default_seed()
        rates = MatkaRate.objects.exclude(game_type_id__in=REMOVED_MATKA_TYPES).order_by('id')
        data = [
            {
                'gameTypeId': r.game_type_id,
                'gameTypeName': r.game_type_name,
                'payoutRatio': r.payout_ratio,
                'minBet': float(r.min_bet),
                'maxBet': float(r.max_bet),
            }
            for r in rates
        ]
        return standard_response(data={'rates': data}, message='Matka rates retrieved.')


class MatkaAdminRateUpdateView(APIView):
    """PATCH / POST /api/matka/admin/rates/<game_type_id>/"""
    permission_classes = [IsAdminOrManagerRole]

    def patch(self, request, game_type_id: str):
        return self._update(request, game_type_id)

    def post(self, request, game_type_id: str):
        return self._update(request, game_type_id)

    def _update(self, request, game_type_id: str):
        new_rate = request.data.get('payoutRatio') or request.data.get('payout_ratio') or ''
        min_bet = request.data.get('minBet') or request.data.get('min_bet')
        max_bet = request.data.get('maxBet') or request.data.get('max_bet')
        r = MatkaService.update_rate(game_type_id, new_rate, min_bet=min_bet, max_bet=max_bet)
        return standard_response(
            data={
                'rate': {
                    'gameTypeId': r.game_type_id,
                    'gameTypeName': r.game_type_name,
                    'payoutRatio': r.payout_ratio,
                    'minBet': float(r.min_bet),
                    'maxBet': float(r.max_bet),
                }
            },
            message=f"Rate updated for {r.game_type_name} ({r.payout_ratio}).",
        )


class MatkaAdminSettlementListView(APIView):
    """GET /api/matka/admin/settlements/"""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        qs = MatkaSettlement.objects.select_related('market').order_by('-settled_at')[:100]
        data = [MatkaService.serialize_settlement(s) for s in qs]
        return standard_response(data={'settlements': data}, message='Matka settlements retrieved.')


class MatkaAdminSettlementVoidView(APIView):
    """POST /api/matka/admin/settlements/<settlement_id>/void/"""
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request, settlement_id: str):
        from core.exceptions import (
            EntityNotFoundException,
            InsufficientBalanceException,
            ValidationException as CoreValidationException,
        )

        try:
            s = MatkaService.void_settlement(settlement_id, admin_user=request.user)
        except EntityNotFoundException:
            return standard_response(
                success=False,
                message='Settlement not found.',
                status_code=status.HTTP_404_NOT_FOUND,
            )
        except InsufficientBalanceException as exc:
            return standard_response(
                success=False,
                message='Cannot reverse settlement: one or more wallets no longer hold the credited coins. Reconcile manually.',
                errors={'detail': str(exc)},
                status_code=status.HTTP_409_CONFLICT,
            )
        except CoreValidationException as exc:
            return standard_response(
                success=False,
                message='Settlement could not be reversed.',
                errors={'detail': getattr(exc, 'message', str(exc))},
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        return standard_response(
            data={'settlement': MatkaService.serialize_settlement(s)},
            message=f"Settlement {s.settlement_id} reversed; bets returned to pending.",
        )


class MatkaAdminHolidayListCreateView(APIView):
    """GET / POST /api/matka/admin/holidays/"""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        qs = MatkaHoliday.objects.all().order_by('-created_at')
        data = [
            {
                'id': h.holiday_id,
                'date': h.date,
                'marketName': h.market_name,
                'reason': h.reason,
                'type': h.holiday_type,
            }
            for h in qs
        ]
        return standard_response(data={'holidays': data}, message='Matka holidays retrieved.')

    def post(self, request):
        h = MatkaHoliday.objects.create(
            holiday_id=f"HOL-{uuid.uuid4().hex[:5].upper()}",
            date=str(request.data.get('date') or ''),
            market_name=str(request.data.get('marketName') or 'All Markets'),
            reason=str(request.data.get('reason') or 'Holiday'),
            holiday_type=str(request.data.get('type') or 'Full Day Close'),
        )
        return standard_response(
            data={
                'holiday': {
                    'id': h.holiday_id,
                    'date': h.date,
                    'marketName': h.market_name,
                    'reason': h.reason,
                    'type': h.holiday_type,
                }
            },
            message='Matka holiday added successfully.',
            status_code=status.HTTP_201_CREATED,
        )


class MatkaAdminHolidayDeleteView(APIView):
    """DELETE /api/matka/admin/holidays/<holiday_id>/"""
    permission_classes = [IsAdminOrManagerRole]

    def delete(self, request, holiday_id: str):
        MatkaHoliday.objects.filter(holiday_id=holiday_id).delete()
        return standard_response(message='Matka holiday deleted.')


class MatkaDeluxePublicStateView(APIView):
    """GET /api/matka/deluxe/ - Live Deluxe Matka market config, rates, holiday, and results."""
    permission_classes = [AllowAny]

    def get(self, request):
        from apps.games.matka.deluxe_service import DeluxeMatkaService

        state = DeluxeMatkaService.get_state()
        return standard_response(data=state, message='Deluxe Matka state retrieved successfully.')


class MatkaDeluxeUserBetsView(APIView):
    """GET /api/matka/deluxe/bets/ - Authenticated user's Deluxe Matka bets."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.games.matka.deluxe_service import DeluxeMatkaService

        bets = DeluxeMatkaService.get_user_bets(request.user)
        return standard_response(data={'bets': bets}, message='Deluxe Matka user bets retrieved successfully.')


class MatkaDeluxePlaceBetView(APIView):
    """POST /api/matka/deluxe/place-bet/ - Place single or batch Deluxe Matka bet slip."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from apps.games.matka.deluxe_service import DeluxeMatkaService

        raw_bets = request.data.get('bets')
        if not raw_bets and (request.data.get('gameType') or request.data.get('game_type')):
            raw_bets = [request.data]
        idem_key = request.data.get('idempotencyKey') or request.data.get('idempotency_key')
        res = DeluxeMatkaService.place_bets(
            user=request.user,
            items=raw_bets or [],
            idempotency_key=idem_key,
        )
        return standard_response(
            data=res,
            message=f"Placed {len(res['placedBets'])} Deluxe Matka bet(s).",
            status_code=status.HTTP_201_CREATED,
        )


class MatkaDeluxeManageView(APIView):
    """GET / PATCH / POST /api/matka/deluxe/manage/ - Admin & Manager Deluxe Matka settings, rates, and holiday."""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        from apps.games.matka.deluxe_service import DeluxeMatkaService

        state = DeluxeMatkaService.get_state()
        return standard_response(data=state, message='Deluxe Matka management state retrieved.')

    def patch(self, request):
        return self._save(request)

    def post(self, request):
        return self._save(request)

    def _save(self, request):
        from apps.games.matka.deluxe_service import DeluxeMatkaService

        state = DeluxeMatkaService.update_settings(request.data)
        return standard_response(data=state, message='Deluxe Matka settings & multipliers saved.')


class MatkaDeluxeDeclareView(APIView):
    """POST /api/matka/deluxe/declare/ - Admin & Manager two-step Open/Close Panna declaration."""
    permission_classes = [IsAdminOrManagerRole]

    def post(self, request):
        from apps.games.matka.deluxe_service import DeluxeMatkaService

        stage = request.data.get('stage') or ''
        panna = request.data.get('panna') or ''
        result_date = request.data.get('date')
        state = DeluxeMatkaService.declare_result(
            admin_user=request.user,
            stage=stage,
            panna=panna,
            result_date=result_date,
        )
        return standard_response(data=state, message=f"Result declared: {state.get('derivedResult', state['formattedResult'])}")


class MatkaDeluxeHistoryView(APIView):
    """GET /api/matka/deluxe/history/ - Admin & Manager Deluxe Matka bet history."""
    permission_classes = [IsAdminOrManagerRole]

    def get(self, request):
        from apps.games.matka.deluxe_service import DeluxeMatkaService

        try:
            page = int(request.query_params.get('page', 1))
        except (TypeError, ValueError):
            page = 1
        try:
            page_size = int(request.query_params.get('page_size', 100))
        except (TypeError, ValueError):
            page_size = 100
        status_filter = request.query_params.get('status', '')
        session_filter = request.query_params.get('session', '')
        search = request.query_params.get('search', '')

        data = DeluxeMatkaService.get_admin_history(
            page=page,
            page_size=page_size,
            status_filter=status_filter,
            session_filter=session_filter,
            search=search,
        )
        return standard_response(data=data, message='Deluxe Matka bet history retrieved.')

