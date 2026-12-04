"""
Satta Matka Business Logic & Settlement Engine:
- Seeds default Bazaars and 11 Matka Game Rates
- Places bets with atomic wallet debit and idempotency protection
- Declares Open / Close / Full results (auto-deriving Open Ank, Close Ank, and Jodi)
- Auto-settles winning/losing tickets and credits user wallets & agent commissions
- Supports Admin market status toggles, rate updates, holidays, and settlement rollbacks
"""
import re
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone

from apps.agents.commission_service import AgentCommissionService
from apps.games.matka.models import (
    MatkaBet,
    MatkaHoliday,
    MatkaMarket,
    MatkaRate,
    MatkaResult,
    MatkaSettlement,
)
from apps.wallet.services.wallet_service import WalletService
from apps.wallets.models import WalletTransaction
from core.exceptions import EntityNotFoundException, ValidationException


DEFAULT_RATES = [
    {
        'game_type_id': 'single_digit',
        'game_type_name': 'Single Digit (Ank)',
        'tagline': 'Pick any single number 0-9',
        'description': 'Matches the single ank of the selected session (Open or Close).',
        'payout_multiplier': Decimal('9.50'),
        'payout_ratio': '1:9.5',
        'min_bet': Decimal('10.00'),
        'max_bet': Decimal('25000.00'),
        'enabled': True,
        'requires_session': True,
        'badge': 'Popular',
    },
    {
        'game_type_id': 'jodi_digit',
        'game_type_name': 'Jodi Digit',
        'tagline': 'Pick 2-digit number 00-99',
        'description': 'Matches the 2-digit pair formed by Open Ank and Close Ank.',
        'payout_multiplier': Decimal('95.00'),
        'payout_ratio': '1:95',
        'min_bet': Decimal('10.00'),
        'max_bet': Decimal('10000.00'),
        'enabled': True,
        'requires_session': False,
        'badge': 'High Win',
    },
    {
        'game_type_id': 'single_pana',
        'game_type_name': 'Single Pana',
        'tagline': 'Pick 3 distinct digits in order',
        'description': 'Matches 3 unique digits out of 120 canonical single panas.',
        'payout_multiplier': Decimal('150.00'),
        'payout_ratio': '1:150',
        'min_bet': Decimal('10.00'),
        'max_bet': Decimal('5000.00'),
        'enabled': True,
        'requires_session': True,
        'badge': '120 Panas',
    },
    {
        'game_type_id': 'double_pana',
        'game_type_name': 'Double Pana',
        'tagline': 'Pick 3 digits with 2 repeated',
        'description': 'Matches 3 digits with one pair repeated out of 90 canonical double panas.',
        'payout_multiplier': Decimal('300.00'),
        'payout_ratio': '1:300',
        'min_bet': Decimal('10.00'),
        'max_bet': Decimal('3000.00'),
        'enabled': True,
        'requires_session': True,
        'badge': '90 Panas',
    },
    {
        'game_type_id': 'triple_pana',
        'game_type_name': 'Triple Pana',
        'tagline': 'Pick all 3 identical digits',
        'description': 'Matches 000, 111, ..., 999.',
        'payout_multiplier': Decimal('800.00'),
        'payout_ratio': '1:800',
        'min_bet': Decimal('10.00'),
        'max_bet': Decimal('1000.00'),
        'enabled': True,
        'requires_session': True,
        'badge': 'Jackpot',
    },
    {
        'game_type_id': 'half_sangam',
        'game_type_name': 'Half Sangam',
        'tagline': 'Pana + Ank or Ank + Pana',
        'description': 'Matches Open Pana with Close Ank, OR Open Ank with Close Pana.',
        'payout_multiplier': Decimal('1400.00'),
        'payout_ratio': '1:1400',
        'min_bet': Decimal('10.00'),
        'max_bet': Decimal('2000.00'),
        'enabled': True,
        'requires_session': False,
        'badge': 'Mega Win',
    },
    {
        'game_type_id': 'full_sangam',
        'game_type_name': 'Full Sangam',
        'tagline': 'Open Pana + Close Pana',
        'description': 'Matches both Open Pana and Close Pana.',
        'payout_multiplier': Decimal('12000.00'),
        'payout_ratio': '1:12000',
        'min_bet': Decimal('10.00'),
        'max_bet': Decimal('1000.00'),
        'enabled': True,
        'requires_session': False,
        'badge': 'Super Jackpot',
    },
    {
        'game_type_id': 'sp_dp_tp',
        'game_type_name': 'SP DP TP',
        'tagline': 'Auto-generate by Single Ank',
        'description': 'Auto-generated Single, Double, and Triple Panas for a Single Ank.',
        'payout_multiplier': Decimal('150.00'),
        'payout_ratio': '1:150',
        'min_bet': Decimal('10.00'),
        'max_bet': Decimal('5000.00'),
        'enabled': True,
        'requires_session': True,
        'badge': 'Combo',
    },
    {
        'game_type_id': 'sp_motor',
        'game_type_name': 'SP Motor',
        'tagline': 'Single Pana Motor Combinations',
        'description': 'Generates all Single Panas from chosen digits.',
        'payout_multiplier': Decimal('150.00'),
        'payout_ratio': '1:150',
        'min_bet': Decimal('10.00'),
        'max_bet': Decimal('5000.00'),
        'enabled': True,
        'requires_session': True,
        'badge': 'Motor',
    },
    {
        'game_type_id': 'dp_motor',
        'game_type_name': 'DP Motor',
        'tagline': 'Double Pana Motor Combinations',
        'description': 'Generates all Double Panas from chosen digits.',
        'payout_multiplier': Decimal('300.00'),
        'payout_ratio': '1:300',
        'min_bet': Decimal('10.00'),
        'max_bet': Decimal('3000.00'),
        'enabled': True,
        'requires_session': True,
        'badge': 'Motor',
    },
    {
        'game_type_id': 'tp_motor',
        'game_type_name': 'TP Motor',
        'tagline': 'Triple Pana Motor Combinations',
        'description': 'Generates Triple Panas from chosen digits.',
        'payout_multiplier': Decimal('800.00'),
        'payout_ratio': '1:800',
        'min_bet': Decimal('10.00'),
        'max_bet': Decimal('1000.00'),
        'enabled': True,
        'requires_session': True,
        'badge': 'Motor',
    },
]

DEFAULT_MARKETS = [
    {
        'market_id': 'kalyan_day',
        'name': 'Kalyan Day',
        'open_time': '14:00',
        'close_time': '19:00',
        'status': MatkaMarket.Status.ACTIVE,
        'live_status': MatkaMarket.LiveStatus.LIVE_OPEN,
        'cutoff_minutes': 5,
        'current_result': '*** - ** - ***',
        'last_open_pana': '128',
        'last_open_ank': '1',
        'last_close_pana': '456',
        'last_close_ank': '5',
        'last_jodi': '15',
        'days_active': [0, 1, 2, 3, 4, 5, 6],
    },
    {
        'market_id': 'milan_day',
        'name': 'Milan Day',
        'open_time': '15:00',
        'close_time': '17:00',
        'status': MatkaMarket.Status.ACTIVE,
        'live_status': MatkaMarket.LiveStatus.LIVE_OPEN,
        'cutoff_minutes': 10,
        'current_result': '347 - 42 - 246',
        'last_open_pana': '347',
        'last_open_ank': '4',
        'last_close_pana': '246',
        'last_close_ank': '2',
        'last_jodi': '42',
        'days_active': [0, 1, 2, 3, 4, 5, 6],
    },
    {
        'market_id': 'rajdhani_night',
        'name': 'Rajdhani Night',
        'open_time': '21:30',
        'close_time': '23:45',
        'status': MatkaMarket.Status.ACTIVE,
        'live_status': MatkaMarket.LiveStatus.LIVE_OPEN,
        'cutoff_minutes': 15,
        'current_result': '580 - 35 - 780',
        'last_open_pana': '580',
        'last_open_ank': '3',
        'last_close_pana': '780',
        'last_close_ank': '5',
        'last_jodi': '35',
        'days_active': [1, 2, 3, 4, 5, 6],
    },
]

RATE_ALIAS_MAP = {
    'single': 'single_digit',
    'jodi': 'jodi_digit',
}


def calc_ank(pana: str) -> str:
    if not pana or len(pana) != 3 or not pana.isdigit():
        return '0'
    return str(sum(int(ch) for ch in pana) % 10)


def classify_pana(pana: str) -> str:
    if not pana or len(pana) != 3 or not pana.isdigit():
        return 'SP'
    unique_count = len(set(pana))
    if unique_count == 1:
        return 'TP'
    if unique_count == 2:
        return 'DP'
    return 'SP'


def ensure_default_seed() -> None:
    if not MatkaRate.objects.exists():
        for r in DEFAULT_RATES:
            MatkaRate.objects.get_or_create(game_type_id=r['game_type_id'], defaults=r)
    if not MatkaMarket.objects.exists():
        today_str = timezone.localdate().isoformat()
        for m in DEFAULT_MARKETS:
            MatkaMarket.objects.get_or_create(
                market_id=m['market_id'],
                defaults={**m, 'last_result_date': today_str},
            )


class MatkaService:
    """Backend service for Matka markets, bets, results, rates, and settlements."""

    @classmethod
    def resolve_market(cls, market_identifier: str) -> MatkaMarket:
        ensure_default_seed()
        ident = str(market_identifier or '').strip()
        m = MatkaMarket.objects.filter(market_id=ident).first()
        if m:
            return m
        if ident.isdigit():
            m = MatkaMarket.objects.filter(id=int(ident)).first()
            if m:
                return m
        # Fallback alias matching for legacy IDs (e.g. m-kalyan-morning -> kalyan_day)
        clean = ident.lower().replace('m-', '').replace('-', '_')
        m = MatkaMarket.objects.filter(market_id__icontains=clean).first() or MatkaMarket.objects.filter(name__icontains=clean.replace('_', ' ')).first()
        if not m:
            raise EntityNotFoundException(message=f"Matka market '{market_identifier}' not found.")
        return m

    @classmethod
    def serialize_market_for_admin(cls, market: MatkaMarket) -> Dict[str, Any]:
        agg = MatkaBet.objects.filter(market=market, status=MatkaBet.Status.PENDING).aggregate(
            cnt=Count('id'), vol=Sum('total_amount')
        )
        time_rem = (
            'Live Betting Active'
            if market.live_status == MatkaMarket.LiveStatus.LIVE_OPEN
            else ('Cutoff Closed - Awaiting Result' if market.live_status == MatkaMarket.LiveStatus.RESULT_AWAITED
                  else ('Emergency Paused' if market.live_status == MatkaMarket.LiveStatus.SUSPENDED else 'Market Closed'))
        )
        return {
            'id': market.market_id,
            'db_id': market.id,
            'name': market.name,
            'openTime': market.open_time,
            'closeTime': market.close_time,
            'status': market.status,
            'liveStatus': market.live_status,
            'currentResult': market.current_result,
            'cutoffMinutes': market.cutoff_minutes,
            'liveBetsCount': int(agg['cnt'] or 0),
            'liveTotalVolume': float(agg['vol'] or 0),
            'timeRemaining': time_rem,
        }

    @classmethod
    def serialize_market_for_user(cls, market: MatkaMarket) -> Dict[str, Any]:
        today_str = timezone.localdate().isoformat()
        user_status = (
            'OPEN'
            if (market.is_active and market.status == MatkaMarket.Status.ACTIVE and market.live_status == MatkaMarket.LiveStatus.LIVE_OPEN)
            else ('RESULT AWAITED' if market.live_status == MatkaMarket.LiveStatus.RESULT_AWAITED else 'CLOSED')
        )
        return {
            'id': market.market_id,
            'name': market.name,
            'openTime': market.open_time,
            'closeTime': market.close_time,
            'openDisplay': market.open_time,
            'closeDisplay': market.close_time,
            'openDate': today_str,
            'closeDate': today_str,
            'status': user_status,
            'daysActive': market.days_active or [0, 1, 2, 3, 4, 5, 6],
            'cutoffMinutesBeforeClose': market.cutoff_minutes,
            'currentResult': market.current_result,
            'lastResult': {
                'openPana': market.last_open_pana or '***',
                'openAnk': market.last_open_ank or '*',
                'closePana': market.last_close_pana or '***',
                'closeAnk': market.last_close_ank or '*',
                'jodi': market.last_jodi or '**',
                'date': market.last_result_date or today_str,
            },
        }

    @classmethod
    def get_rates_dict_for_user(cls) -> Dict[str, Any]:
        ensure_default_seed()
        rates = MatkaRate.objects.all().order_by('id')
        return {
            r.game_type_id: {
                'type': r.game_type_id,
                'name': r.game_type_name.replace(' (Ank)', ''),
                'tagline': r.tagline,
                'description': r.description,
                'minBet': float(r.min_bet),
                'maxBet': float(r.max_bet),
                'payoutMultiplier': float(r.payout_multiplier),
                'payoutRatioText': r.payout_ratio.replace(':', ' : '),
                'enabled': r.enabled,
                'requiresSession': r.requires_session,
                'badge': r.badge,
            }
            for r in rates
        }

    @classmethod
    @transaction.atomic
    def create_market(cls, data: Dict[str, Any]) -> MatkaMarket:
        ensure_default_seed()
        name = (data.get('name') or '').strip()
        if not name:
            raise ValidationException(message="Market name is required.")
        raw_id = re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')
        market_id = (data.get('market_id') or data.get('id') or f"{raw_id}_{uuid.uuid4().hex[:4]}").strip()
        if MatkaMarket.objects.filter(market_id=market_id).exists():
            market_id = f"{raw_id}_{uuid.uuid4().hex[:6]}"
        live_status = (data.get('liveStatus') or data.get('live_status') or MatkaMarket.LiveStatus.LIVE_OPEN).strip()
        status_val = 'closed' if live_status == 'closed' else ('suspended' if live_status == 'suspended' else 'active')
        return MatkaMarket.objects.create(
            market_id=market_id,
            name=name,
            open_time=str(data.get('openTime') or data.get('open_time') or '14:00'),
            close_time=str(data.get('closeTime') or data.get('close_time') or '19:00'),
            cutoff_minutes=int(data.get('cutoffMinutes') or data.get('cutoff_minutes') or 10),
            current_result=str(data.get('currentResult') or data.get('current_result') or '*** - ** - ***'),
            status=status_val,
            live_status=live_status,
            days_active=data.get('daysActive') or [0, 1, 2, 3, 4, 5, 6],
            last_result_date=timezone.localdate().isoformat(),
        )

    @classmethod
    @transaction.atomic
    def update_market_status(cls, market_identifier: str, live_status: str) -> MatkaMarket:
        market = cls.resolve_market(market_identifier)
        ls = str(live_status or '').strip().lower()
        if ls not in MatkaMarket.LiveStatus.values:
            raise ValidationException(message=f"Invalid liveStatus '{live_status}'.")
        market.live_status = ls
        market.status = 'closed' if ls == 'closed' else ('suspended' if ls == 'suspended' else 'active')
        market.save(update_fields=['live_status', 'status', 'updated_at'])
        return market

    @classmethod
    @transaction.atomic
    def place_bet(
        cls,
        user,
        market_id: str,
        game_type: str,
        session: str,
        numbers: List[str],
        amount_per_number: Any,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        ensure_default_seed()
        if idempotency_key:
            existing = MatkaBet.objects.filter(user=user, idempotency_key=idempotency_key).select_related('market').first()
            if existing:
                wallet = WalletService.get_or_create_wallet(user)
                return {
                    'success': True,
                    'message': 'Bet confirmed successfully.',
                    'bet': cls.serialize_bet_for_user(existing),
                    'newBalance': float(wallet.available_coins),
                    'duplicate_prevented': True,
                }

        market = cls.resolve_market(market_id)
        if not market.is_active or market.status != MatkaMarket.Status.ACTIVE or market.live_status != MatkaMarket.LiveStatus.LIVE_OPEN:
            raise ValidationException(message=f"Betting is currently closed for {market.name}.")

        gt = RATE_ALIAS_MAP.get(str(game_type).strip().lower(), str(game_type).strip().lower())
        rate = MatkaRate.objects.filter(game_type_id=gt).first()
        if not rate:
            raise ValidationException(message=f"Unsupported Matka game type '{game_type}'.")
        if not rate.enabled:
            raise ValidationException(message=f"{rate.game_type_name} is currently disabled.")

        if not numbers or not isinstance(numbers, list):
            raise ValidationException(message="At least one number selection is required.")
        clean_numbers = [str(n).strip() for n in numbers if str(n).strip()]
        if not clean_numbers:
            raise ValidationException(message="Valid number selections are required.")

        amt = Decimal(str(amount_per_number))
        if amt < rate.min_bet or amt > rate.max_bet:
            raise ValidationException(
                message=f"Amount per number must be between {rate.min_bet} and {rate.max_bet} coins."
            )

        clean_session = str(session or 'OPEN').strip().upper()
        if clean_session not in MatkaBet.Session.values:
            clean_session = MatkaBet.Session.FULL

        total_amount = (amt * Decimal(len(clean_numbers))).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        potential_win = (amt * rate.payout_multiplier).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        bet_id = f"MBET-{timezone.now().strftime('%m%d%H%M')}-{uuid.uuid4().hex[:5].upper()}"

        wallet, _tx = WalletService.debit_coins(
            user=user,
            amount=total_amount,
            category=WalletTransaction.Category.GAME_BET,
            reference_id=bet_id,
            description=f"Matka Bet: {market.name} ({rate.game_type_name}) {', '.join(clean_numbers[:5])}",
        )

        bet = MatkaBet.objects.create(
            bet_id=bet_id,
            user=user,
            market=market,
            game_type=gt,
            game_type_name=rate.game_type_name,
            session=clean_session,
            numbers=clean_numbers,
            amount_per_number=amt,
            total_amount=total_amount,
            payout_multiplier=rate.payout_multiplier,
            potential_win=potential_win,
            status=MatkaBet.Status.PENDING,
            idempotency_key=idempotency_key,
        )

        return {
            'success': True,
            'message': f"Bet confirmed on {market.name} ({', '.join(clean_numbers)})",
            'bet': cls.serialize_bet_for_user(bet),
            'newBalance': float(wallet.available_coins),
        }

    @classmethod
    def _evaluate_bet_hit(
        cls,
        bet: MatkaBet,
        open_pana: str,
        open_ank: str,
        close_pana: str,
        close_ank: str,
        jodi: str,
        stage: str,
    ) -> Tuple[Optional[bool], List[str]]:
        """
        Evaluate a pending MatkaBet against declared Open/Close/Full result.
        Returns (None, []) if the bet waits for the CLOSE session (e.g. close/jodi/sangam during open_only),
        or (True/False, winning_numbers_list) when settled.
        """
        if stage == 'open_only' and bet.session in ('CLOSE', 'FULL'):
            return None, []
        if stage == 'open_only' and bet.game_type in ('jodi_digit', 'half_sangam', 'full_sangam'):
            return None, []

        winning_nums: List[str] = []
        for num in (bet.numbers or []):
            s = str(num).strip()
            gt = bet.game_type
            matched = False
            if gt == 'single_digit':
                if bet.session == 'OPEN' and s == open_ank:
                    matched = True
                elif bet.session == 'CLOSE' and close_ank and s == close_ank:
                    matched = True
            elif gt == 'jodi_digit':
                if jodi and s == jodi:
                    matched = True
            elif gt in ('single_pana', 'double_pana', 'triple_pana', 'sp_dp_tp', 'sp_motor', 'dp_motor', 'tp_motor'):
                if bet.session == 'OPEN' and open_pana and s == open_pana:
                    matched = True
                elif bet.session == 'CLOSE' and close_pana and s == close_pana:
                    matched = True
            elif gt == 'half_sangam':
                if open_pana and close_ank and s == f"{open_pana}-{close_ank}":
                    matched = True
                elif open_ank and close_pana and s == f"{open_ank}-{close_pana}":
                    matched = True
            elif gt == 'full_sangam':
                if open_pana and close_pana and s == f"{open_pana}-{close_pana}":
                    matched = True
            if matched:
                winning_nums.append(s)

        return (len(winning_nums) > 0), winning_nums

    @classmethod
    @transaction.atomic
    def declare_result(
        cls,
        admin_user,
        market_id: str,
        open_pana: str = '',
        close_pana: str = '',
        stage: str = 'full',
        result_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        market = MatkaMarket.objects.select_for_update().get(id=cls.resolve_market(market_id).id)
        st = (stage or 'full').strip().lower()
        op = (open_pana or '').strip()
        cp = (close_pana or '').strip()
        rdate = (result_date or timezone.localdate().isoformat()).strip()

        if st == 'close_only':
            if not cp or len(cp) != 3 or not cp.isdigit():
                raise ValidationException(message="Close Pana must be a 3-digit number.")
            if not op:
                op = market.last_open_pana or '128'
            oa = market.last_open_ank or calc_ank(op)
            ca = calc_ank(cp)
            jodi = f"{oa}{ca}"
            formatted = f"{op} - {jodi} - {cp}"
        elif st == 'open_only':
            if not op or len(op) != 3 or not op.isdigit():
                raise ValidationException(message="Open Pana must be a 3-digit number.")
            oa = calc_ank(op)
            ca = ''
            jodi = f"{oa}*"
            cp = ''
            formatted = f"{op} - {oa}* - ***"
        else:
            st = 'full'
            if not op or len(op) != 3 or not op.isdigit() or not cp or len(cp) != 3 or not cp.isdigit():
                raise ValidationException(message="Both Open Pana and Close Pana must be 3-digit numbers.")
            oa = calc_ank(op)
            ca = calc_ank(cp)
            jodi = f"{oa}{ca}"
            formatted = f"{op} - {jodi} - {cp}"

        # Persist Market & MatkaResult
        market.current_result = formatted
        market.last_open_pana = op
        market.last_open_ank = oa
        market.last_close_pana = cp
        market.last_close_ank = ca
        market.last_jodi = jodi if len(jodi) == 2 and '*' not in jodi else ''
        market.last_result_date = rdate
        market.live_status = (
            MatkaMarket.LiveStatus.RESULT_AWAITED if st == 'open_only' else MatkaMarket.LiveStatus.CLOSED
        )
        market.status = MatkaMarket.Status.ACTIVE if st == 'open_only' else MatkaMarket.Status.CLOSED
        market.save()

        res_id = f"res_{market.market_id}_{rdate}_{uuid.uuid4().hex[:4]}"
        result_obj = MatkaResult.objects.create(
            result_id=res_id,
            market=market,
            result_date=rdate,
            open_pana=op,
            open_ank=oa,
            close_pana=cp,
            close_ank=ca,
            jodi=jodi,
            stage=st,
            declared_by=admin_user if (admin_user and getattr(admin_user, 'is_authenticated', False)) else None,
        )

        # Auto-settle PENDING bets for this market
        rates_map = {r.game_type_id: r.payout_multiplier for r in MatkaRate.objects.all()}
        pending_bets = list(
            MatkaBet.objects.select_for_update()
            .filter(market=market, status=MatkaBet.Status.PENDING)
            .select_related('user')
        )
        evaluated = 0
        won_count = 0
        total_credited = Decimal('0.00')
        now = timezone.now()

        for bet in pending_bets:
            is_win, win_nums = cls._evaluate_bet_hit(
                bet=bet,
                open_pana=op,
                open_ank=oa,
                close_pana=cp,
                close_ank=ca,
                jodi=jodi,
                stage=st,
            )
            if is_win is None:
                continue

            evaluated += 1
            if is_win:
                won_count += 1
                multiplier = bet.payout_multiplier
                if bet.game_type == 'sp_dp_tp':
                    hit_cls = classify_pana(win_nums[0])
                    if hit_cls == 'SP':
                        multiplier = rates_map.get('single_pana', Decimal('150.00'))
                    elif hit_cls == 'DP':
                        multiplier = rates_map.get('double_pana', Decimal('300.00'))
                    elif hit_cls == 'TP':
                        multiplier = rates_map.get('triple_pana', Decimal('800.00'))

                gross_win = (Decimal(len(win_nums)) * bet.amount_per_number * multiplier).quantize(
                    Decimal('0.01'), rounding=ROUND_HALF_UP
                )
                dist = AgentCommissionService.distribute_win_with_commission(
                    user=bet.user,
                    gross_payout=gross_win,
                    reference_id=bet.bet_id,
                    description=f"Matka Win: {market.name} ({bet.game_type_name}) {', '.join(win_nums)}",
                    category=WalletTransaction.Category.GAME_WIN,
                )
                net_win = dist['net_user_payout']
                bet.status = MatkaBet.Status.WON
                bet.won_amount = net_win
                bet.winning_numbers = win_nums
                bet.settled_at = now
                bet.save(update_fields=['status', 'won_amount', 'winning_numbers', 'settled_at', 'updated_at'])
                total_credited += net_win
            else:
                bet.status = MatkaBet.Status.LOST
                bet.won_amount = Decimal('0.00')
                bet.settled_at = now
                bet.save(update_fields=['status', 'won_amount', 'settled_at', 'updated_at'])
                AgentCommissionService.credit_admin_loss(
                    user=bet.user,
                    loss_amount=bet.total_amount,
                    reference_id=bet.bet_id,
                    description=f"Matka Loss: {market.name} ({bet.game_type_name})",
                )

        settlement_obj = MatkaSettlement.objects.create(
            settlement_id=f"SET-{uuid.uuid4().hex[:6].upper()}",
            market=market,
            result=result_obj,
            declared_result=formatted,
            total_bets_evaluated=evaluated,
            won_bets_count=won_count,
            total_credited=total_credited,
            status=MatkaSettlement.Status.COMPLETED,
            settled_by=admin_user if (admin_user and getattr(admin_user, 'is_authenticated', False)) else None,
        )

        return {
            'derivedResult': formatted,
            'result': cls.serialize_result(result_obj),
            'settlement': cls.serialize_settlement(settlement_obj),
            'market': cls.serialize_market_for_admin(market),
        }

    @classmethod
    @transaction.atomic
    def update_rate(cls, game_type_id: str, new_rate: str, min_bet=None, max_bet=None) -> MatkaRate:
        ensure_default_seed()
        gt = RATE_ALIAS_MAP.get(str(game_type_id).strip().lower(), str(game_type_id).strip().lower())
        rate = MatkaRate.objects.filter(game_type_id=gt).first()
        if not rate:
            raise EntityNotFoundException(message=f"Matka rate '{game_type_id}' not found.")

        raw = str(new_rate or '').strip()
        if raw:
            rate.payout_ratio = raw
            m = re.search(r':\s*([\d.,]+)$', raw)
            num_str = (m.group(1) if m else raw).replace(',', '')
            try:
                rate.payout_multiplier = Decimal(num_str)
            except Exception:
                raise ValidationException(message=f"Invalid payout ratio '{new_rate}'. Use format like '1:95'.")
        if min_bet is not None:
            rate.min_bet = Decimal(str(min_bet))
        if max_bet is not None:
            rate.max_bet = Decimal(str(max_bet))
        rate.save()
        return rate

    @staticmethod
    def serialize_result(r: MatkaResult) -> Dict[str, Any]:
        return {
            'id': r.result_id,
            'marketId': r.market.market_id,
            'marketName': r.market.name,
            'date': r.result_date,
            'openPana': r.open_pana,
            'openAnk': r.open_ank,
            'closePana': r.close_pana,
            'closeAnk': r.close_ank,
            'jodi': r.jodi,
            'stage': r.stage,
            'declaredAt': r.declared_at.isoformat() if r.declared_at else '',
        }

    @staticmethod
    def serialize_bet_for_user(b: MatkaBet) -> Dict[str, Any]:
        return {
            'id': b.bet_id,
            'userId': b.user.username,
            'marketId': b.market.market_id,
            'marketName': b.market.name,
            'gameType': b.game_type,
            'gameTypeName': b.game_type_name,
            'session': b.session,
            'numbers': b.numbers,
            'amountPerNumber': float(b.amount_per_number),
            'totalAmount': float(b.total_amount),
            'potentialPayout': float(b.potential_win),
            'payoutMultiplier': float(b.payout_multiplier),
            'status': b.status,
            'wonAmount': float(b.won_amount),
            'winningNumbers': b.winning_numbers,
            'createdAt': b.created_at.isoformat() if b.created_at else '',
            'settledAt': b.settled_at.isoformat() if b.settled_at else None,
        }

    @staticmethod
    def serialize_bet_for_admin(b: MatkaBet) -> Dict[str, Any]:
        status_map = {'PENDING': 'open', 'WON': 'won', 'LOST': 'lost', 'CANCELLED': 'cancelled'}
        nums_str = ', '.join(str(x) for x in (b.numbers or []))
        label = f"{nums_str} ({b.session})" if b.session in ('OPEN', 'CLOSE') else nums_str
        return {
            'id': b.bet_id,
            'userId': f"USR-{b.user_id}",
            'username': b.user.username,
            'marketName': b.market.name,
            'gameType': b.game_type_name,
            'number': label,
            'stake': float(b.total_amount),
            'potentialWin': float(b.potential_win),
            'status': status_map.get(b.status, 'open'),
            'placedAt': b.created_at.strftime('%Y-%m-%d %H:%M') if b.created_at else '',
        }

    @staticmethod
    def serialize_settlement(s: MatkaSettlement) -> Dict[str, Any]:
        return {
            'id': s.settlement_id,
            'marketName': s.market.name,
            'declaredResult': s.declared_result,
            'settledAt': s.settled_at.strftime('%Y-%m-%d %H:%M') if s.settled_at else '',
            'totalBetsEvaluated': s.total_bets_evaluated,
            'wonBetsCount': s.won_bets_count,
            'totalCredited': float(s.total_credited),
            'status': s.status,
        }

