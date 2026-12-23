"""
Sports Betting & Settlement Service.

Integrates with WalletService for atomic coin debits (on bet placement) and
credits (on WIN / VOID settlement). Supports Cricket Database automated result
lookup (when completed match results are available) and admin settlement overrides.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import logging
from typing import Any, Dict, List, Optional, Tuple

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.sports.models import SportsBet, SportsEvent
from apps.wallets.models import WalletTransaction
from apps.wallets.services import (
    InsufficientBalanceException,
    WalletFrozenException,
    WalletService,
)

from .betfair_vendor_client import BetfairVendorClient, BetfairVendorError
from .cricket_service import CricketDatabaseService

logger = logging.getLogger('apps.sports')

TWO_DP = Decimal('0.01')
VALID_SPORTS = {'cricket', 'football', 'tennis', 'horse-racing', 'greyhound'}


class SportsBetError(Exception):
    """Structured error raised by sports bet placement or settlement."""

    def __init__(
        self,
        message: str,
        code: str = 'SPORTS_BET_ERROR',
        status_code: int = 400,
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


def _to_decimal(raw_val: Any, field_name: str) -> Decimal:
    try:
        dec = Decimal(str(raw_val)).quantize(TWO_DP, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise SportsBetError(f'Invalid decimal value for {field_name}.', code='INVALID_INPUT', status_code=400) from exc
    return dec


def _normalize_sport(raw_sport: str) -> str:
    s = str(raw_sport or 'cricket').strip().lower().replace('_', '-')
    if s == 'soccer':
        s = 'football'
    elif s in ('horseracing', 'horse'):
        s = 'horse-racing'
    elif s in ('greyhounds', 'greyhound-racing'):
        s = 'greyhound'
    if s not in VALID_SPORTS:
        raise SportsBetError(f"Unsupported sport '{s}'.", code='INVALID_SPORT', status_code=400)
    return s


def _wallet_snapshot(user) -> Dict[str, Any]:
    wallet = WalletService.get_or_create_wallet(user)
    return {
        'available_coins': float(wallet.available_coins),
        'locked_coins': float(wallet.locked_coins),
        'total_balance': float(wallet.total_balance),
    }


class SportsBettingService:
    """Service layer for placing sports bets and settling outcomes against vendor results."""

    @classmethod
    @transaction.atomic
    def place_bets(cls, user, raw_items: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not isinstance(raw_items, list) or len(raw_items) == 0:
            raise SportsBetError('At least one bet item is required.', code='EMPTY_BET_SLIP', status_code=400)
        if len(raw_items) > 20:
            raise SportsBetError('Cannot place more than 20 bets in one slip.', code='TOO_MANY_BETS', status_code=400)

        created_bets: List[SportsBet] = []
        for idx, item in enumerate(raw_items):
            if not isinstance(item, dict):
                raise SportsBetError(f'Bet item #{idx + 1} must be an object.', code='INVALID_INPUT', status_code=400)

            sport = _normalize_sport(item.get('sport') or 'cricket')
            event_id = str(item.get('eventId') or item.get('event_id') or '').strip()[:128]
            event_name = str(item.get('eventName') or item.get('event_name') or '').strip()[:255]
            competition_name = str(item.get('competitionName') or item.get('competition_name') or '').strip()[:200]
            market_id = str(item.get('marketId') or item.get('market_id') or '').strip()[:128]
            market_name = str(item.get('marketName') or item.get('market_name') or 'Match Odds').strip()[:180]
            selection_id = str(item.get('selectionId') or item.get('selection_id') or item.get('runnerId') or '').strip()[:128]
            runner_name = str(item.get('runnerName') or item.get('runner_name') or '').strip()[:200]

            raw_market_type = str(item.get('marketType') or item.get('market_type') or 'MATCH_ODDS').strip().upper()
            if raw_market_type not in SportsBet.MarketType.values:
                raw_market_type = SportsBet.MarketType.MATCH_ODDS

            raw_side = str(item.get('betSide') or item.get('bet_side') or item.get('type') or 'BACK').strip().upper()
            if raw_side in ('YES', 'BACK'):
                bet_side = SportsBet.BetSide.BACK
            elif raw_side in ('NO', 'LAY'):
                bet_side = SportsBet.BetSide.LAY
            else:
                raise SportsBetError('betSide must be BACK or LAY.', code='INVALID_BET_SIDE', status_code=400)

            if not event_id or not market_id or not selection_id or not runner_name:
                raise SportsBetError(
                    'eventId, marketId, selectionId, and runnerName are required.',
                    code='MISSING_FIELDS',
                    status_code=400,
                )

            stake = _to_decimal(item.get('stake'), 'stake')
            if stake < Decimal('1.00') or stake > Decimal('1000000.00'):
                raise SportsBetError('Stake must be between 1 and 1,000,000 coins.', code='INVALID_STAKE', status_code=400)

            line_val_raw = item.get('lineValue') if item.get('lineValue') is not None else item.get('line_value')
            line_value = _to_decimal(line_val_raw, 'lineValue') if line_val_raw not in (None, '') else None

            if raw_market_type == SportsBet.MarketType.FANCY:
                raw_odds = item.get('odds')
                odds = _to_decimal(raw_odds, 'odds') if raw_odds not in (None, '') else Decimal('2.00')
                if odds <= Decimal('1.00'):
                    odds = Decimal('2.00')
                risk_amount = stake
                potential_profit = (stake * (odds - Decimal('1.00'))).quantize(TWO_DP, rounding=ROUND_HALF_UP)
            else:
                odds = _to_decimal(item.get('odds'), 'odds')
                if odds <= Decimal('1.00') or odds > Decimal('1000.00'):
                    raise SportsBetError('Odds must be greater than 1.00.', code='INVALID_ODDS', status_code=400)
                if bet_side == SportsBet.BetSide.BACK:
                    risk_amount = stake
                    potential_profit = (stake * (odds - Decimal('1.00'))).quantize(TWO_DP, rounding=ROUND_HALF_UP)
                else:
                    # Exchange Lay: player risks liability = stake * (odds - 1), wins stake if selection loses
                    risk_amount = (stake * (odds - Decimal('1.00'))).quantize(TWO_DP, rounding=ROUND_HALF_UP)
                    potential_profit = stake

            if risk_amount <= Decimal('0.00'):
                raise SportsBetError('Calculated bet risk must be greater than zero.', code='INVALID_STAKE', status_code=400)

            bet = SportsBet.objects.create(
                user=user,
                sport=sport,
                event_id=event_id,
                event_name=event_name or f'Event {event_id}',
                competition_name=competition_name,
                market_id=market_id,
                market_name=market_name,
                market_type=raw_market_type,
                selection_id=selection_id,
                runner_name=runner_name,
                bet_side=bet_side,
                odds=odds,
                line_value=line_value,
                stake=stake,
                risk_amount=risk_amount,
                potential_profit=potential_profit,
                status=SportsBet.BetStatus.PENDING,
            )

            try:
                WalletService.debit_coins(
                    user=user,
                    amount=risk_amount,
                    category=WalletTransaction.Category.GAME_BET,
                    description=f"Sports {bet_side} bet on {runner_name} ({market_name}) @ {odds}",
                    reference_id=f"SPORTS-BET-{bet.id}",
                    performed_by=user,
                )
            except InsufficientBalanceException as exc:
                raise SportsBetError(
                    'Insufficient coin balance to place this bet.',
                    code='INSUFFICIENT_BALANCE',
                    status_code=400,
                    details=getattr(exc, 'detail', {}) if isinstance(getattr(exc, 'detail', None), dict) else {},
                ) from exc
            except (WalletFrozenException, ValidationError) as exc:
                raise SportsBetError(str(exc), code='WALLET_ERROR', status_code=400) from exc

            created_bets.append(bet)

        return {
            'bets': created_bets,
            'wallet': _wallet_snapshot(user),
        }

    @classmethod
    @transaction.atomic
    def _apply_settlement(
        cls,
        bet_id: int,
        *,
        won: Optional[bool],
        is_void: bool = False,
        winner_selection_id: str = '',
        result_summary: str = '',
    ) -> Optional[SportsBet]:
        bet = SportsBet.objects.select_for_update().select_related('user').filter(id=bet_id).first()
        if bet is None or bet.status != SportsBet.BetStatus.PENDING:
            return None

        if is_void:
            bet.status = SportsBet.BetStatus.VOID
            bet.payout_amount = bet.risk_amount
            WalletService.credit_coins(
                user=bet.user,
                amount=bet.risk_amount,
                category=WalletTransaction.Category.REFUND,
                description=f"Sports bet refunded ({bet.runner_name} - {bet.event_name})",
                reference_id=f"SPORTS-VOID-{bet.id}",
                performed_by=bet.user,
            )
        elif won:
            payout = (bet.risk_amount + bet.potential_profit).quantize(TWO_DP, rounding=ROUND_HALF_UP)
            bet.status = SportsBet.BetStatus.WON
            bet.payout_amount = payout
            WalletService.credit_coins(
                user=bet.user,
                amount=payout,
                category=WalletTransaction.Category.GAME_WIN,
                description=f"Sports WIN payout on {bet.runner_name} ({bet.market_name})",
                reference_id=f"SPORTS-WIN-{bet.id}",
                performed_by=bet.user,
            )
        else:
            bet.status = SportsBet.BetStatus.LOST
            bet.payout_amount = Decimal('0.00')

        bet.winner_selection_id = str(winner_selection_id or '')[:128]
        bet.result_summary = str(result_summary or '')[:255]
        bet.settled_at = timezone.now()
        bet.save(update_fields=['status', 'payout_amount', 'winner_selection_id', 'result_summary', 'settled_at'])
        return bet

    @staticmethod
    def _evaluate_cricket_database_outcome(
        bet: SportsBet,
        result_info: Dict[str, Any],
    ) -> Tuple[Optional[bool], bool, str, str]:
        if not result_info.get('completed'):
            return None, False, '', ''
        result_text = str(result_info.get('resultText') or '').strip()
        if result_info.get('isVoid'):
            return None, True, '', result_text or 'Match Void / No Result'
        winner_name = str(result_info.get('winnerName') or '').strip()
        if not winner_name or bet.market_type == SportsBet.MarketType.FANCY:
            return None, False, '', ''
        runner_norm = str(bet.runner_name or '').strip().lower()
        winner_norm = winner_name.lower()
        selection_matched = (
            runner_norm == winner_norm
            or winner_norm in runner_norm
            or runner_norm in winner_norm
        )
        won = selection_matched if bet.bet_side == SportsBet.BetSide.BACK else (not selection_matched)
        return won, False, winner_name, result_text or f'Winner: {winner_name}'

    @staticmethod
    def _evaluate_betfair_outcome(
        bet: SportsBet,
        result_item: Dict[str, Any],
    ) -> Tuple[Optional[bool], bool, str, str]:
        if result_item.get('isRefund'):
            return None, True, '', 'Market Void / Refunded'
        winner_id = str(result_item.get('winnerSelectionId') or '').strip()
        if not winner_id:
            return None, False, '', ''
        selection_matched = str(bet.selection_id).strip() == winner_id
        won = selection_matched if bet.bet_side == SportsBet.BetSide.BACK else (not selection_matched)
        return won, False, winner_id, f'Winner Selection: {winner_id}'

    @staticmethod
    def _evaluate_fancy_outcome(
        bet: SportsBet,
        fancy_item: Dict[str, Any],
    ) -> Tuple[Optional[bool], bool, str, str]:
        if fancy_item.get('isCancel'):
            return None, True, '', f"Cancelled: {fancy_item.get('fancyName') or bet.runner_name}"
        if not fancy_item.get('isDeclare'):
            return None, False, '', ''
        decision_raw = fancy_item.get('decisionRun')
        if decision_raw in (None, ''):
            return None, False, '', ''
        try:
            decision_run = Decimal(str(decision_raw))
        except (InvalidOperation, ValueError):
            return None, False, '', ''
        line = bet.line_value if bet.line_value is not None else Decimal('0')
        won = (decision_run >= line) if bet.bet_side == SportsBet.BetSide.BACK else (decision_run < line)
        return won, False, str(decision_run), f'Declared Run: {decision_run} (Line: {line})'

    @classmethod
    def sync_and_settle_user_bets(cls, user, *, refresh: bool = True) -> Dict[str, Any]:
        pending = list(SportsBet.objects.filter(user=user, status=SportsBet.BetStatus.PENDING))
        newly_settled: List[SportsBet] = []

        if pending:
            standard_market_ids = sorted({
                b.market_id
                for b in pending
                if b.market_type in (SportsBet.MarketType.MATCH_ODDS, SportsBet.MarketType.BOOKMAKER)
            })
            results_by_market: Dict[str, Dict[str, Any]] = {}
            if standard_market_ids and BetfairVendorClient.get_config().get('enabled', True):
                try:
                    for r in BetfairVendorClient.get_betfair_results(standard_market_ids, refresh=refresh):
                        if r.get('marketId'):
                            results_by_market[str(r['marketId'])] = r
                except BetfairVendorError as exc:
                    logger.info('Skipping betfairResults auto-settle check: %s', exc.message)

            fancy_event_ids = sorted({
                b.event_id for b in pending if b.market_type == SportsBet.MarketType.FANCY
            })
            fancy_by_event: Dict[str, List[Dict[str, Any]]] = {}
            if fancy_event_ids and BetfairVendorClient.get_config().get('enabled', True):
                for eid in fancy_event_ids:
                    try:
                        fancy_by_event[eid] = BetfairVendorClient.get_fancy_result(eid, refresh=refresh)
                    except BetfairVendorError as exc:
                        logger.info('Skipping fancyResult auto-settle check for event=%s: %s', eid, exc.message)

            # Optional Cricket Database fallback when a Cricket bet is still unsettled and key is present.
            cricket_event_ids = sorted({
                b.event_id
                for b in pending
                if b.sport == SportsEvent.SportType.CRICKET
                and b.market_type in (SportsBet.MarketType.MATCH_ODDS, SportsBet.MarketType.BOOKMAKER)
                and str(b.market_id) not in results_by_market
            })
            cricket_results: Dict[str, Dict[str, Any]] = {}
            for eid in cricket_event_ids:
                res_info = CricketDatabaseService.get_match_result_for_settlement(eid)
                if res_info:
                    cricket_results[eid] = res_info

            for bet in pending:
                outcome: Tuple[Optional[bool], bool, str, str] = (None, False, '', '')
                if bet.market_type in (SportsBet.MarketType.MATCH_ODDS, SportsBet.MarketType.BOOKMAKER):
                    res_item = results_by_market.get(str(bet.market_id))
                    if res_item:
                        outcome = cls._evaluate_betfair_outcome(bet, res_item)
                    elif bet.sport == SportsEvent.SportType.CRICKET and bet.event_id in cricket_results:
                        outcome = cls._evaluate_cricket_database_outcome(bet, cricket_results[bet.event_id])
                else:
                    for fr in fancy_by_event.get(bet.event_id, []):
                        fr_sel = str(fr.get('selectionId') or '').strip()
                        fr_name = str(fr.get('fancyName') or '').strip().lower()
                        if (fr_sel and fr_sel == str(bet.selection_id).strip()) or (
                            fr_name and fr_name == bet.runner_name.strip().lower()
                        ):
                            outcome = cls._evaluate_fancy_outcome(bet, fr)
                            break

                won, is_void, winner_sel, summary = outcome
                if is_void or won is not None:
                    settled = cls._apply_settlement(
                        bet.id,
                        won=won,
                        is_void=is_void,
                        winner_selection_id=winner_sel,
                        result_summary=summary,
                    )
                    if settled is not None:
                        newly_settled.append(settled)

        return {
            'settledCount': len(newly_settled),
            'settledBets': newly_settled,
            'wallet': _wallet_snapshot(user),
        }

    @classmethod
    def admin_settle_market(
        cls,
        *,
        market_id: str,
        winner_selection_id: str = '',
        is_refund: bool = False,
        decision_run: Optional[Decimal] = None,
    ) -> Dict[str, Any]:
        clean_market_id = str(market_id or '').strip()
        if not clean_market_id:
            raise SportsBetError('market_id is required.', code='INVALID_INPUT', status_code=400)
        if not is_refund and not str(winner_selection_id or '').strip() and decision_run is None:
            raise SportsBetError(
                'Provide winner_selection_id, decision_run, or is_refund=true.',
                code='INVALID_INPUT',
                status_code=400,
            )

        pending = list(SportsBet.objects.filter(market_id=clean_market_id, status=SportsBet.BetStatus.PENDING))
        settled_list: List[SportsBet] = []
        clean_winner = str(winner_selection_id or '').strip()

        for bet in pending:
            if is_refund:
                settled = cls._apply_settlement(
                    bet.id,
                    won=None,
                    is_void=True,
                    winner_selection_id='',
                    result_summary='Market Voided by Admin',
                )
            elif bet.market_type == SportsBet.MarketType.FANCY and decision_run is not None:
                line = bet.line_value if bet.line_value is not None else Decimal('0')
                won = (decision_run >= line) if bet.bet_side == SportsBet.BetSide.BACK else (decision_run < line)
                settled = cls._apply_settlement(
                    bet.id,
                    won=won,
                    is_void=False,
                    winner_selection_id=str(decision_run),
                    result_summary=f'Admin Declared Run: {decision_run} (Line: {line})',
                )
            else:
                sel_match = str(bet.selection_id).strip() == clean_winner
                won = sel_match if bet.bet_side == SportsBet.BetSide.BACK else (not sel_match)
                settled = cls._apply_settlement(
                    bet.id,
                    won=won,
                    is_void=False,
                    winner_selection_id=clean_winner,
                    result_summary=f'Admin Winner Selection: {clean_winner}',
                )
            if settled is not None:
                settled_list.append(settled)

        return {
            'marketId': clean_market_id,
            'settledCount': len(settled_list),
            'bets': settled_list,
        }

    @classmethod
    def list_user_bets(cls, user, *, sync: bool = False, status_filter: str = 'all') -> Dict[str, Any]:
        sync_summary = {'settledCount': 0}
        if sync:
            res = cls.sync_and_settle_user_bets(user, refresh=False)
            sync_summary = {'settledCount': res['settledCount']}

        qs = SportsBet.objects.filter(user=user)
        norm_st = str(status_filter or 'all').strip().upper()
        if norm_st in SportsBet.BetStatus.values:
            qs = qs.filter(status=norm_st)

        return {
            'bets': list(qs[:100]),
            'settledCount': sync_summary['settledCount'],
            'wallet': _wallet_snapshot(user),
        }

