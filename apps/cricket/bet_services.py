"""Transactional service for placing Team Side and Ball-by-Ball Cricket coin bets."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import uuid

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.wallets.models import WalletTransaction
from apps.wallets.services import (
    InsufficientBalanceException,
    WalletFrozenException,
    WalletService,
)

from .models import CricketBet


class CricketBetError(Exception):
    """Raised when cricket bet input or wallet validation fails."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _to_decimal(raw_val, field_name: str) -> Decimal:
    try:
        val = Decimal(str(raw_val))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise CricketBetError(f'Invalid numeric value for {field_name}.') from exc
    return val.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


class CricketBetService:
    """Validates cricket bets and atomically debits user wallet coins."""

    @staticmethod
    def serialize_bet(bet: CricketBet) -> dict:
        return {
            'id': bet.id,
            'matchId': bet.match_id,
            'matchName': bet.match_name,
            'betCategory': bet.bet_category,
            'side': bet.side,
            'selection': bet.selection,
            'overLabel': bet.over_label,
            'odds': float(bet.odds),
            'stake': float(bet.stake),
            'potentialPayout': float(bet.potential_payout),
            'status': bet.status,
            'referenceId': bet.reference_id,
            'createdAt': bet.created_at.isoformat() if bet.created_at else None,
        }

    @classmethod
    @transaction.atomic
    def place_bet(cls, user, payload: dict) -> dict:
        match_id = str(payload.get('match_id') or payload.get('matchId') or '').strip()
        match_name = str(payload.get('match_name') or payload.get('matchName') or '').strip()
        bet_category = str(
            payload.get('bet_category') or payload.get('betCategory') or CricketBet.BetCategory.TEAM_SIDE
        ).strip().upper()
        side = str(payload.get('side') or CricketBet.BetSide.BACK).strip().lower()
        selection = str(payload.get('selection') or '').strip()
        over_label = str(payload.get('over_label') or payload.get('overLabel') or '').strip()

        if not match_id or not selection:
            raise CricketBetError('match_id and selection are required.')
        if not match_name:
            match_name = match_id
        if bet_category not in (CricketBet.BetCategory.TEAM_SIDE, CricketBet.BetCategory.BALL_BY_BALL):
            raise CricketBetError('bet_category must be TEAM_SIDE or BALL_BY_BALL.')
        if side not in (CricketBet.BetSide.BACK, CricketBet.BetSide.LAY):
            raise CricketBetError('side must be back or lay.')

        stake = _to_decimal(payload.get('stake') or payload.get('coins'), 'stake')
        if stake < Decimal('1.00'):
            raise CricketBetError('Stake must be at least 1 coin.')

        raw_odds = payload.get('odds') if payload.get('odds') is not None else '2.00'
        odds = _to_decimal(raw_odds, 'odds')
        if odds < Decimal('1.01') or odds > Decimal('100.00'):
            raise CricketBetError('Odds must be between 1.01 and 100.00.')

        if side == CricketBet.BetSide.BACK:
            potential_payout = (stake * odds).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        else:
            divisor = max(odds - Decimal('1.00'), Decimal('0.01'))
            potential_payout = (stake + (stake / divisor)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        ref_id = f"CRICBET-{user.id}-{uuid.uuid4().hex[:12].upper()}"
        desc_label = f"{bet_category}: {selection} ({side.upper()} @ {odds}) on {match_name}"
        if over_label:
            desc_label += f" [{over_label}]"

        try:
            wallet, _tx = WalletService.debit_coins(
                user=user,
                amount=stake,
                category=WalletTransaction.Category.GAME_BET,
                description=desc_label[:255],
                reference_id=ref_id,
                performed_by=user,
            )
        except InsufficientBalanceException as exc:
            raise CricketBetError('Insufficient coin balance to place this cricket bet.', status_code=400) from exc
        except (WalletFrozenException, ValidationError) as exc:
            raise CricketBetError(str(exc), status_code=400) from exc

        bet = CricketBet.objects.create(
            user=user,
            match_id=match_id[:120],
            match_name=match_name[:255],
            bet_category=bet_category,
            side=side,
            selection=selection[:160],
            over_label=over_label[:64],
            odds=odds,
            stake=stake,
            potential_payout=potential_payout,
            reference_id=ref_id,
        )

        return {
            'bet': cls.serialize_bet(bet),
            'wallet_balance': float(wallet.available_coins),
        }

    @classmethod
    def list_user_bets(cls, user, match_id: str = '', limit: int = 50) -> list[dict]:
        qs = CricketBet.objects.filter(user=user)
        if match_id:
            qs = qs.filter(match_id=match_id)
        safe_limit = max(1, min(int(limit or 50), 100))
        return [cls.serialize_bet(b) for b in qs[:safe_limit]]

