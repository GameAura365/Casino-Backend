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
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

IST_TZ = ZoneInfo('Asia/Kolkata')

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

FEATURED_WEEKDAY_MARKETS = [
    {
        'weekday': 0,  # Sunday (JS getDay() == 0)
        'market_id': 'sunday-bazar',
        'name': 'Sunday Star Bazar',
        'open_time': '11:30',
        'close_time': '17:30',
        'cutoff_minutes': 10,
        'days_active': [0],
    },
    {
        'weekday': 1,  # Monday
        'market_id': 'kalyan-monday',
        'name': 'Kalyan Morning',
        'open_time': '11:00',
        'close_time': '16:00',
        'cutoff_minutes': 10,
        'days_active': [1],
    },
    {
        'weekday': 2,  # Tuesday
        'market_id': 'milan-tuesday',
        'name': 'Milan Day',
        'open_time': '15:00',
        'close_time': '17:30',
        'cutoff_minutes': 10,
        'days_active': [2],
    },
    {
        'weekday': 3,  # Wednesday
        'market_id': 'rajdhani-wednesday',
        'name': 'Rajdhani Day',
        'open_time': '15:15',
        'close_time': '17:45',
        'cutoff_minutes': 10,
        'days_active': [3],
    },
    {
        'weekday': 4,  # Thursday
        'market_id': 'time-thursday',
        'name': 'Time Bazar',
        'open_time': '13:00',
        'close_time': '15:30',
        'cutoff_minutes': 10,
        'days_active': [4],
    },
    {
        'weekday': 5,  # Friday
        'market_id': 'sridevi-friday',
        'name': 'Sridevi Day',
        'open_time': '11:35',
        'close_time': '18:30',
        'cutoff_minutes': 10,
        'days_active': [5],
    },
    {
        'weekday': 6,  # Saturday
        'market_id': 'madhur-saturday',
        'name': 'Madhur Day',
        'open_time': '13:30',
        'close_time': '16:30',
        'cutoff_minutes': 10,
        'days_active': [6],
    },
]
FEATURED_BY_WEEKDAY = {item['weekday']: item for item in FEATURED_WEEKDAY_MARKETS}
FEATURED_MARKET_IDS = {item['market_id'] for item in FEATURED_WEEKDAY_MARKETS}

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

SEEDED_DEFAULT_MARKET_IDS = FEATURED_MARKET_IDS | {m['market_id'] for m in DEFAULT_MARKETS} | {'deluxe-matka'}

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


def _ist_now(reference: Optional[datetime] = None) -> datetime:
    base = reference or timezone.now()
    if timezone.is_naive(base):
        base = timezone.make_aware(base, timezone.utc)
    return base.astimezone(IST_TZ)


def _js_weekday(dt: datetime) -> int:
    """Match JS Date.getDay(): 0=Sunday .. 6=Saturday."""
    return (dt.weekday() + 1) % 7


def _parse_hhmm_on_date(time_str: str, base_dt: datetime) -> datetime:
    try:
        h_str, m_str = str(time_str or '00:00').split(':')[:2]
        return base_dt.replace(hour=int(h_str), minute=int(m_str), second=0, microsecond=0)
    except (ValueError, TypeError):
        return base_dt.replace(hour=0, minute=0, second=0, microsecond=0)


def _generate_seed_panna_pair(market_id: str, date_iso: str) -> Tuple[str, str, str, str, str]:
    """Generate deterministic ascending 3-digit open/close panna and ank/jodi for initial history."""
    h = 0
    for ch in f"{market_id}:{date_iso}":
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF

    def digit(offset: int) -> int:
        return (h + offset * 7) % 10

    open_digits = sorted(digit(i) for i in (1, 2, 3))
    close_digits = sorted(digit(i) for i in (4, 5, 6))
    open_pana = ''.join(str(d) for d in open_digits)
    close_pana = ''.join(str(d) for d in close_digits)
    open_ank = str(sum(open_digits) % 10)
    close_ank = str(sum(close_digits) % 10)
    jodi = f"{open_ank}{close_ank}"
    return open_pana, open_ank, close_pana, close_ank, jodi


def _seed_featured_history_for_market(market: MatkaMarket, now_ist: datetime) -> None:
    """Seed 6 past days (+ open_only for today if already open) only when market has no results."""
    if MatkaResult.objects.filter(market=market).exists():
        return
    today_date = now_ist.date()
    for offset in range(1, 7):
        past_date_str = (today_date - timedelta(days=offset)).isoformat()
        op, oa, cp, ca, jodi = _generate_seed_panna_pair(market.market_id, past_date_str)
        MatkaResult.objects.create(
            result_id=f"seed_{market.market_id}_{past_date_str}",
            market=market,
            result_date=past_date_str,
            open_pana=op,
            open_ank=oa,
            close_pana=cp,
            close_ank=ca,
            jodi=jodi,
            stage=MatkaResult.Stage.FULL,
        )

    open_at = _parse_hhmm_on_date(market.open_time, now_ist)
    close_at = _parse_hhmm_on_date(market.close_time, now_ist)
    today_str = today_date.isoformat()
    op, oa, cp, ca, jodi = _generate_seed_panna_pair(market.market_id, today_str)
    if open_at <= now_ist <= close_at:
        MatkaResult.objects.create(
            result_id=f"seed_{market.market_id}_{today_str}",
            market=market,
            result_date=today_str,
            open_pana=op,
            open_ank=oa,
            close_pana='',
            close_ank='',
            jodi=f"{oa}*",
            stage=MatkaResult.Stage.OPEN_ONLY,
        )
        market.last_open_pana = op
        market.last_open_ank = oa
        market.last_close_pana = ''
        market.last_close_ank = ''
        market.last_jodi = ''
        market.last_result_date = today_str
        market.current_result = f"{op} - {oa}* - ***"
        market.save()
    elif now_ist > close_at:
        MatkaResult.objects.create(
            result_id=f"seed_{market.market_id}_{today_str}",
            market=market,
            result_date=today_str,
            open_pana=op,
            open_ank=oa,
            close_pana=cp,
            close_ank=ca,
            jodi=jodi,
            stage=MatkaResult.Stage.FULL,
        )
        market.last_open_pana = op
        market.last_open_ank = oa
        market.last_close_pana = cp
        market.last_close_ank = ca
        market.last_jodi = jodi
        market.last_result_date = today_str
        market.current_result = f"{op} - {jodi} - {cp}"
        market.save()


def ensure_default_seed() -> None:
    if not MatkaRate.objects.exists():
        for r in DEFAULT_RATES:
            MatkaRate.objects.get_or_create(game_type_id=r['game_type_id'], defaults=r)

    now_ist = _ist_now()
    today_str = now_ist.date().isoformat()
    if not MatkaMarket.objects.exists():
        for m in DEFAULT_MARKETS:
            MatkaMarket.objects.get_or_create(
                market_id=m['market_id'],
                defaults={**m, 'last_result_date': today_str},
            )

    if MatkaMarket.objects.filter(market_id__in=FEATURED_MARKET_IDS).count() < len(FEATURED_WEEKDAY_MARKETS):
        for cfg in FEATURED_WEEKDAY_MARKETS:
            mkt, created = MatkaMarket.objects.get_or_create(
                market_id=cfg['market_id'],
                defaults={
                    'name': cfg['name'],
                    'open_time': cfg['open_time'],
                    'close_time': cfg['close_time'],
                    'status': MatkaMarket.Status.ACTIVE,
                    'live_status': MatkaMarket.LiveStatus.LIVE_OPEN,
                    'cutoff_minutes': cfg['cutoff_minutes'],
                    'current_result': '*** - ** - ***',
                    'days_active': cfg['days_active'],
                    'last_result_date': today_str,
                },
            )
            if created or not MatkaResult.objects.filter(market=mkt).exists():
                _seed_featured_history_for_market(mkt, now_ist)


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
    def get_today_featured_market(cls, now_override: Optional[datetime] = None) -> MatkaMarket:
        ensure_default_seed()
        now_dt = _ist_now(now_override)
        today_str = now_dt.date().isoformat()
        custom = (
            MatkaMarket.objects.exclude(market_id__in=SEEDED_DEFAULT_MARKET_IDS)
            .filter(is_active=True)
            .filter(
                Q(status__in=[MatkaMarket.Status.ACTIVE, MatkaMarket.Status.SUSPENDED])
                | Q(last_result_date=today_str)
            )
            # Last admin action wins: create, edit, status toggle or result
            # declaration all bump updated_at, so the single live market card
            # always reflects the market the admin touched most recently.
            .order_by('-updated_at', '-created_at', '-id')
            .first()
        )
        if custom is not None:
            return custom
        weekday = _js_weekday(now_dt)
        cfg = FEATURED_BY_WEEKDAY.get(weekday, FEATURED_WEEKDAY_MARKETS[0])
        return cls.resolve_market(cfg['market_id'])

    @classmethod
    def get_today_featured_market_id(cls, now_override: Optional[datetime] = None) -> str:
        return cls.get_today_featured_market(now_override).market_id

    @classmethod
    def serialize_market_for_admin(
        cls, market: MatkaMarket, featured_market_id: Optional[str] = None
    ) -> Dict[str, Any]:
        if featured_market_id is None:
            featured_market_id = cls.get_today_featured_market_id()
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
            'isFeaturedToday': market.market_id == featured_market_id,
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
    def update_market(cls, market_identifier: str, payload: Dict[str, Any]) -> MatkaMarket:
        market = cls.resolve_market(market_identifier)
        data = payload or {}
        update_fields = []

        if 'name' in data and data.get('name') is not None:
            name = str(data.get('name')).strip()
            if not name:
                raise ValidationException(message='Market name cannot be empty.')
            market.name = name
            update_fields.append('name')

        open_val = data.get('openTime', data.get('open_time'))
        if open_val is not None:
            open_str = str(open_val).strip()
            if not re.match(r'^\d{2}:\d{2}$', open_str):
                raise ValidationException(message='openTime must be in HH:MM format.')
            market.open_time = open_str
            update_fields.append('open_time')

        close_val = data.get('closeTime', data.get('close_time'))
        if close_val is not None:
            close_str = str(close_val).strip()
            if not re.match(r'^\d{2}:\d{2}$', close_str):
                raise ValidationException(message='closeTime must be in HH:MM format.')
            market.close_time = close_str
            update_fields.append('close_time')

        cutoff_val = data.get('cutoffMinutes', data.get('cutoff_minutes'))
        if cutoff_val is not None and cutoff_val != '':
            try:
                cutoff = int(cutoff_val)
            except (TypeError, ValueError):
                raise ValidationException(message='cutoffMinutes must be an integer.')
            if cutoff < 0:
                raise ValidationException(message='cutoffMinutes must be non-negative.')
            market.cutoff_minutes = cutoff
            update_fields.append('cutoff_minutes')

        ls_val = data.get('liveStatus', data.get('live_status'))
        if ls_val is not None and ls_val != '':
            ls = str(ls_val).strip().lower()
            if ls not in MatkaMarket.LiveStatus.values:
                raise ValidationException(message=f"Invalid liveStatus '{ls_val}'.")
            market.live_status = ls
            market.status = 'closed' if ls == 'closed' else ('suspended' if ls == 'suspended' else 'active')
            update_fields.extend(['live_status', 'status'])

        res_val = data.get('currentResult', data.get('current_result'))
        parsed_result = None
        if res_val is not None:
            res_str = str(res_val).strip()
            market.current_result = res_str
            update_fields.append('current_result')
            today_str = _ist_now().date().isoformat()
            parts = [p.strip() for p in res_str.split('-')]
            op = parts[0] if len(parts) >= 1 and re.match(r'^\d{3}$', parts[0]) else ''
            cp = parts[2] if len(parts) >= 3 and re.match(r'^\d{3}$', parts[2]) else ''
            jd = parts[1] if len(parts) >= 2 and re.match(r'^\d{2}$', parts[1]) else ''
            if op and cp:
                oa = calc_ank(op)
                ca = calc_ank(cp)
                jd = jd or f"{oa}{ca}"
                market.last_open_pana = op
                market.last_open_ank = oa
                market.last_close_pana = cp
                market.last_close_ank = ca
                market.last_jodi = jd
                market.last_result_date = today_str
                update_fields.extend([
                    'last_open_pana', 'last_open_ank', 'last_close_pana',
                    'last_close_ank', 'last_jodi', 'last_result_date',
                ])
                parsed_result = ('full', op, oa, cp, ca, jd, today_str)
            elif op:
                oa = calc_ank(op)
                jodi_partial = f"{oa}*"
                market.last_open_pana = op
                market.last_open_ank = oa
                market.last_close_pana = ''
                market.last_close_ank = ''
                market.last_jodi = ''
                market.last_result_date = today_str
                update_fields.extend([
                    'last_open_pana', 'last_open_ank', 'last_close_pana',
                    'last_close_ank', 'last_jodi', 'last_result_date',
                ])
                parsed_result = ('open_only', op, oa, '', '', jodi_partial, today_str)
            elif '*' in res_str:
                market.last_open_pana = ''
                market.last_open_ank = ''
                market.last_close_pana = ''
                market.last_close_ank = ''
                market.last_jodi = ''
                update_fields.extend([
                    'last_open_pana', 'last_open_ank', 'last_close_pana',
                    'last_close_ank', 'last_jodi',
                ])
                MatkaResult.objects.filter(market=market, result_date=today_str).delete()

        if not update_fields:
            return market

        update_fields.append('updated_at')
        market.save(update_fields=list(dict.fromkeys(update_fields)))

        if parsed_result:
            st, op, oa, cp, ca, jd, today_str = parsed_result
            existing_res = MatkaResult.objects.filter(market=market, result_date=today_str).order_by('-declared_at').first()
            if existing_res:
                existing_res.open_pana = op
                existing_res.open_ank = oa
                existing_res.close_pana = cp
                existing_res.close_ank = ca
                existing_res.jodi = jd
                existing_res.stage = st
                existing_res.declared_at = timezone.now()
                existing_res.save()
            else:
                MatkaResult.objects.create(
                    result_id=f"res_{market.market_id}_{today_str}_{uuid.uuid4().hex[:4]}",
                    market=market,
                    result_date=today_str,
                    open_pana=op,
                    open_ank=oa,
                    close_pana=cp,
                    close_ank=ca,
                    jodi=jd,
                    stage=st,
                )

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
            # Normalize blanks to NULL so the (user, idempotency_key) unique
            # constraint only applies to real client-supplied keys.
            idempotency_key=(idempotency_key or None),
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
        rdate = (result_date or _ist_now().date().isoformat()).strip()
        existing_res = (
            MatkaResult.objects.select_for_update()
            .filter(market=market, result_date=rdate)
            .order_by('-declared_at')
            .first()
        )

        if st == 'close_only':
            if not cp or len(cp) != 3 or not cp.isdigit():
                raise ValidationException(message="Close Pana must be a 3-digit number.")
            if not op:
                op = (existing_res.open_pana if existing_res and existing_res.open_pana else market.last_open_pana) or '128'
            oa = calc_ank(op)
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

        # Re-declaration guard: a result that has already been settled must be
        # voided first, otherwise a corrected declaration would double-settle
        # (old winners keep coins, a second settlement row claims new totals).
        if existing_res and MatkaSettlement.objects.filter(
            result=existing_res,
            status=MatkaSettlement.Status.COMPLETED,
            total_bets_evaluated__gt=0,
        ).exists() and (
            existing_res.stage == MatkaResult.Stage.FULL or existing_res.stage == st
        ):
            raise ValidationException(
                message=(
                    "This result has already been settled. Void the existing "
                    "settlement before declaring a corrected result."
                )
            )
        if existing_res and existing_res.stage == st:
            MatkaSettlement.objects.filter(
                result=existing_res,
                status=MatkaSettlement.Status.COMPLETED,
                total_bets_evaluated=0,
            ).update(status=MatkaSettlement.Status.ROLLED_BACK)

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

        if existing_res:
            existing_res.open_pana = op
            existing_res.open_ank = oa
            existing_res.close_pana = cp
            existing_res.close_ank = ca
            existing_res.jodi = jodi
            existing_res.stage = st
            existing_res.declared_by = (
                admin_user if (admin_user and getattr(admin_user, 'is_authenticated', False)) else existing_res.declared_by
            )
            existing_res.declared_at = timezone.now()
            existing_res.save()
            result_obj = existing_res
        else:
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
        settled_bet_ids = []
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
            settled_bet_ids.append(bet.id)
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
        if settled_bet_ids:
            MatkaBet.objects.filter(id__in=settled_bet_ids).update(settlement=settlement_obj)

        return {
            'derivedResult': formatted,
            'result': cls.serialize_result(result_obj),
            'settlement': cls.serialize_settlement(settlement_obj),
            'market': cls.serialize_market_for_admin(market),
        }

    @classmethod
    @transaction.atomic
    def void_settlement(cls, settlement_id: str, admin_user=None) -> MatkaSettlement:
        """
        Reverses a completed Matka settlement and returns its bets to PENDING.

        The original settlement credited winners through
        AgentCommissionService.distribute_win_with_commission (player net +
        admin commission) and credited losers' stakes to the admin wallet via
        credit_admin_loss. Voiding must reverse those ledger movements, not just
        flip a status flag.

        Reversal is atomic: if any wallet lacks the balance to reverse (for
        example winnings already spent), the whole void aborts so coins cannot
        be silently created. The admin must reconcile manually in that case.
        """
        settlement = (
            MatkaSettlement.objects.select_for_update()
            .filter(settlement_id=settlement_id)
            .first()
        )
        if not settlement:
            raise EntityNotFoundException(message="Settlement not found.")
        if settlement.status == MatkaSettlement.Status.ROLLED_BACK:
            return settlement

        bets = list(
            MatkaBet.objects.select_for_update()
            .filter(settlement=settlement)
            .select_related('user')
        )
        if not bets:
            # Backward compatibility for settlements created before bets were
            # linked: match settled bets for the same market around the
            # settlement timestamp.
            window = timedelta(minutes=5)
            bets = list(
                MatkaBet.objects.select_for_update()
                .filter(
                    market=settlement.market,
                    status__in=[MatkaBet.Status.WON, MatkaBet.Status.LOST],
                    settled_at__gte=settlement.settled_at - window,
                    settled_at__lte=settlement.settled_at + window,
                )
                .select_related('user')
            )

        actor = admin_user if getattr(admin_user, 'is_authenticated', False) else None
        zero = Decimal('0.00')

        for bet in bets:
            if bet.status == MatkaBet.Status.WON:
                user_credit = (
                    WalletTransaction.objects.filter(
                        user=bet.user,
                        reference_id=bet.bet_id,
                        transaction_type=WalletTransaction.TransactionType.CREDIT,
                        category=WalletTransaction.Category.GAME_WIN,
                    )
                    .order_by('-id')
                    .first()
                )
                if user_credit and user_credit.amount > zero:
                    WalletService.debit_coins(
                        user=bet.user,
                        amount=user_credit.amount,
                        category=WalletTransaction.Category.ADMIN_ADJUSTMENT,
                        description=f"Matka settlement void reversal: {bet.bet_id}",
                        reference_id=f"VOID-{bet.bet_id}",
                        performed_by=actor,
                    )
                admin_commission = (
                    WalletTransaction.objects.filter(
                        reference_id=bet.bet_id,
                        transaction_type=WalletTransaction.TransactionType.CREDIT,
                        category=WalletTransaction.Category.ADMIN_ADJUSTMENT,
                    )
                    .exclude(user=bet.user)
                    .order_by('-id')
                    .first()
                )
                if admin_commission and admin_commission.amount > zero:
                    WalletService.debit_coins(
                        user=admin_commission.user,
                        amount=admin_commission.amount,
                        category=WalletTransaction.Category.ADMIN_ADJUSTMENT,
                        description=f"Matka settlement void reversal (commission): {bet.bet_id}",
                        reference_id=f"VOID-COMM-{bet.bet_id}",
                        performed_by=actor,
                    )
            elif bet.status == MatkaBet.Status.LOST:
                admin_loss = (
                    WalletTransaction.objects.filter(
                        reference_id=f"LOSS-{bet.bet_id}",
                        transaction_type=WalletTransaction.TransactionType.CREDIT,
                        category=WalletTransaction.Category.ADMIN_ADJUSTMENT,
                    )
                    .order_by('-id')
                    .first()
                )
                if admin_loss and admin_loss.amount > zero:
                    WalletService.debit_coins(
                        user=admin_loss.user,
                        amount=admin_loss.amount,
                        category=WalletTransaction.Category.ADMIN_ADJUSTMENT,
                        description=f"Matka settlement void reversal (loss): {bet.bet_id}",
                        reference_id=f"VOID-LOSS-{bet.bet_id}",
                        performed_by=actor,
                    )

            bet.status = MatkaBet.Status.PENDING
            bet.won_amount = zero
            bet.winning_numbers = []
            bet.settled_at = None
            bet.settlement = None
            bet.save(
                update_fields=[
                    'status', 'won_amount', 'winning_numbers', 'settled_at', 'settlement', 'updated_at'
                ]
            )

        settlement.status = MatkaSettlement.Status.ROLLED_BACK
        settlement.save(update_fields=['status', 'updated_at'])
        return settlement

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

    @classmethod
    def compute_schedule_status(
        cls, market: MatkaMarket, now_ist: Optional[datetime] = None, today_result_obj: Optional[MatkaResult] = None
    ) -> Dict[str, Any]:
        now_dt = _ist_now(now_ist)
        open_at = _parse_hhmm_on_date(market.open_time, now_dt)
        close_at = _parse_hhmm_on_date(market.close_time, now_dt)

        def fmt_countdown(total_secs: int) -> str:
            secs = max(0, int(total_secs))
            h, rem = divmod(secs, 3600)
            m, s = divmod(rem, 60)
            return f"{h:02d}:{m:02d}:{s:02d}"

        if now_dt < open_at:
            state = 'BEFORE_OPEN'
            status_label = 'Waiting'
            next_event_label = 'Opens in'
            diff_secs = max(0, int((open_at - now_dt).total_seconds()))
        elif (
            today_result_obj is not None
            and today_result_obj.stage in (MatkaResult.Stage.FULL, MatkaResult.Stage.CLOSE_ONLY)
            and bool(today_result_obj.close_pana)
        ) or market.live_status in (MatkaMarket.LiveStatus.CLOSED, MatkaMarket.LiveStatus.SUSPENDED) or now_dt > close_at:
            state = 'CLOSED'
            status_label = 'Closed'
            next_event_label = 'Next open in'
            tomorrow = now_dt + timedelta(days=1)
            next_cfg = FEATURED_BY_WEEKDAY.get(_js_weekday(tomorrow))
            next_open = _parse_hhmm_on_date(next_cfg['open_time'] if next_cfg else market.open_time, tomorrow)
            diff_secs = max(0, int((next_open - now_dt).total_seconds()))
        elif (today_result_obj is not None and bool(today_result_obj.open_pana)) or market.live_status == MatkaMarket.LiveStatus.RESULT_AWAITED:
            state = 'OPEN_REVEALED'
            status_label = 'Live'
            next_event_label = 'Closes in'
            diff_secs = max(0, int((close_at - now_dt).total_seconds()))
        else:
            state = 'OPEN_REVEALED'
            status_label = 'Live'
            next_event_label = 'Closes in'
            diff_secs = max(0, int((close_at - now_dt).total_seconds()))

        return {
            'state': state,
            'statusLabel': status_label,
            'countdown': fmt_countdown(diff_secs),
            'countdownSeconds': diff_secs,
            'nextEventLabel': next_event_label,
        }

    @staticmethod
    def redact_result_for_state(
        result_obj: Optional[MatkaResult], state: str, date_iso: str
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {'date': date_iso}
        if not result_obj:
            return payload

        # Before the market opens, no result data may be exposed — even if an
        # admin has pre-declared an open/close pana for this date.
        if state == 'BEFORE_OPEN':
            return payload

        has_open = bool(result_obj.open_pana)
        has_close = bool(result_obj.close_pana)
        if has_open:
            payload['openPanna'] = result_obj.open_pana

        if state == 'CLOSED' or has_close:
            if result_obj.jodi and '*' not in result_obj.jodi:
                payload['jodi'] = result_obj.jodi
            if has_close:
                payload['closePanna'] = result_obj.close_pana
        return payload

    @classmethod
    def get_today_result_for_user(
        cls, market_identifier: str, now_override: Optional[datetime] = None
    ) -> Dict[str, Any]:
        market = cls.resolve_market(market_identifier)
        now_dt = _ist_now(now_override)
        today_str = now_dt.date().isoformat()
        res_obj = (
            MatkaResult.objects.filter(market=market, result_date=today_str)
            .order_by('-declared_at')
            .first()
        )
        sched = cls.compute_schedule_status(market, now_dt, res_obj)
        return cls.redact_result_for_state(res_obj, sched['state'], today_str)

    @classmethod
    def get_market_history_for_user(
        cls, market_identifier: str, days: int = 7, now_override: Optional[datetime] = None
    ) -> List[Dict[str, Any]]:
        market = cls.resolve_market(market_identifier)
        now_dt = _ist_now(now_override)
        today_str = now_dt.date().isoformat()
        count = max(1, min(int(days or 7), 30))
        qs = (
            MatkaResult.objects.filter(market=market, result_date__lt=today_str)
            .order_by('-result_date', '-declared_at')[:count]
        )
        history: List[Dict[str, Any]] = []
        seen_dates = set()
        for r in qs:
            if r.result_date in seen_dates:
                continue
            seen_dates.add(r.result_date)
            item: Dict[str, Any] = {'date': r.result_date}
            if r.open_pana:
                item['openPanna'] = r.open_pana
            if r.jodi and '*' not in r.jodi:
                item['jodi'] = r.jodi
            if r.close_pana:
                item['closePanna'] = r.close_pana
            history.append(item)

        if not history:
            fallback_qs = (
                MatkaResult.objects.filter(result_date__lt=today_str)
                .select_related('market')
                .order_by('-result_date', '-declared_at')[: count * 3]
            )
            for r in fallback_qs:
                if r.result_date in seen_dates:
                    continue
                seen_dates.add(r.result_date)
                item: Dict[str, Any] = {'date': r.result_date}
                if r.open_pana:
                    item['openPanna'] = r.open_pana
                if r.jodi and '*' not in r.jodi:
                    item['jodi'] = r.jodi
                if r.close_pana:
                    item['closePanna'] = r.close_pana
                history.append(item)
                if len(history) >= count:
                    break
        return history

    @classmethod
    def get_featured_market_payload(
        cls, days: int = 7, now_override: Optional[datetime] = None
    ) -> Dict[str, Any]:
        ensure_default_seed()
        now_dt = _ist_now(now_override)
        today_str = now_dt.date().isoformat()
        market = cls.get_today_featured_market(now_dt)

        res_obj = (
            MatkaResult.objects.filter(market=market, result_date=today_str)
            .order_by('-declared_at')
            .first()
        )
        status_info = cls.compute_schedule_status(market, now_dt, res_obj)
        today_result = cls.redact_result_for_state(res_obj, status_info['state'], today_str)
        history = cls.get_market_history_for_user(market.market_id, days=days, now_override=now_dt)
        return {
            'market': {
                'id': market.market_id,
                'name': market.name,
                'openTime': market.open_time,
                'closeTime': market.close_time,
            },
            'status': status_info,
            'todayResult': today_result,
            'history': history,
            'serverTime': now_dt.isoformat(),
        }

