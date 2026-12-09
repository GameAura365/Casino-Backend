"""
Deluxe Matka Business Logic & Settlement Integration Service.

Serves the single daily DELUXE MATKA market across all three portals:
- User Portal: live market config/cut-offs/holiday/rates, real-wallet bet slip
  placement, personal bet history, and declared panel chart overlays.
- Admin & Casino Manager Portals: view/update settings & multipliers, mark/clear
  holiday, two-step result declaration (Open Panna -> Close Panna) with automatic
  wallet settlement, and live paginated bet history.
"""
import re
import uuid
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.games.matka.models import (
    MatkaBet,
    MatkaHoliday,
    MatkaMarket,
    MatkaRate,
    MatkaResult,
)
from apps.games.matka.services import (
    MatkaService,
    _ist_now,
    calc_ank,
    ensure_default_seed,
)
from apps.wallet.services.wallet_service import WalletService
from apps.wallets.models import WalletTransaction
from core.exceptions import ValidationException


DELUXE_MARKET_ID = 'deluxe-matka'
DELUXE_MARKET_NAME = 'DELUXE MATKA'
DELUXE_CHART_TITLE = 'DELUXE MATKA PANEL CHART'

DELUXE_RATE_DEFS = [
    {
        'id': 'SINGLE_ANK',
        'backend_type': 'single_digit',
        'label': 'Single Ank',
        'multiplier': 9,
        'requires_session': True,
    },
    {
        'id': 'JODI',
        'backend_type': 'jodi_digit',
        'label': 'Jodi',
        'multiplier': 90,
        'requires_session': False,
    },
    {
        'id': 'SINGLE_PANNA',
        'backend_type': 'single_pana',
        'label': 'Single Panna',
        'multiplier': 140,
        'requires_session': True,
    },
    {
        'id': 'DOUBLE_PANNA',
        'backend_type': 'double_pana',
        'label': 'Double Panna',
        'multiplier': 280,
        'requires_session': True,
    },
    {
        'id': 'TRIPLE_PANNA',
        'backend_type': 'triple_pana',
        'label': 'Triple Panna',
        'multiplier': 600,
        'requires_session': True,
    },
    {
        'id': 'HALF_SANGAM',
        'backend_type': 'half_sangam',
        'label': 'Half Sangam',
        'multiplier': 1000,
        'requires_session': True,
    },
    {
        'id': 'FULL_SANGAM',
        'backend_type': 'full_sangam',
        'label': 'Full Sangam',
        'multiplier': 10000,
        'requires_session': False,
    },
]

DELUXE_DEF_BY_ID = {d['id']: d for d in DELUXE_RATE_DEFS}
BACKEND_TO_DELUXE_DEF = {d['backend_type']: d for d in DELUXE_RATE_DEFS}
DEFAULT_DELUXE_RATES_MAP = {d['id']: d['multiplier'] for d in DELUXE_RATE_DEFS}


class DeluxeMatkaService:
    """Cohesive backend service for Deluxe Matka across User, Admin, and Manager portals."""

    @staticmethod
    def matka_digit_rank(digit: str) -> int:
        if digit == '0':
            return 10
        if digit.isdigit() and 1 <= int(digit) <= 9:
            return int(digit)
        return -1

    @classmethod
    def validate_panna(
        cls, raw: str, expected_kind: Optional[str] = None
    ) -> Tuple[bool, Optional[str], str]:
        value = str(raw or '').strip()
        if not re.match(r'^\d{3}$', value):
            return False, None, 'Panna must be exactly 3 digits.'
        r0 = cls.matka_digit_rank(value[0])
        r1 = cls.matka_digit_rank(value[1])
        r2 = cls.matka_digit_rank(value[2])
        if r0 > r1 or r1 > r2:
            return (
                False,
                None,
                'Enter a valid 3-digit Panna in non-decreasing Matka order (1..9, 0).',
            )
        unique_count = len(set(value))
        kind = 'single' if unique_count == 3 else ('double' if unique_count == 2 else 'triple')
        if expected_kind and kind != expected_kind:
            labels = {
                'single': 'Single Panna (3 distinct digits)',
                'double': 'Double Panna (2 identical digits)',
                'triple': 'Triple Panna (3 identical digits)',
            }
            return False, kind, f"Expected a {labels[expected_kind]}."
        return True, kind, ''

    @classmethod
    def validate_bet_number(cls, game_type_id: str, raw_number: str) -> str:
        cleaned = str(raw_number or '').strip()
        gt = str(game_type_id or '').strip().upper()
        if gt not in DELUXE_DEF_BY_ID:
            raise ValidationException(message=f"Unsupported Deluxe Matka game type '{game_type_id}'.")

        if gt == 'SINGLE_ANK':
            if not re.match(r'^\d$', cleaned):
                raise ValidationException(message='Enter a single digit (0-9).')
            return cleaned
        if gt == 'JODI':
            if not re.match(r'^\d{2}$', cleaned):
                raise ValidationException(message='Enter a 2-digit Jodi (00-99).')
            return cleaned
        if gt in ('SINGLE_PANNA', 'DOUBLE_PANNA', 'TRIPLE_PANNA'):
            expected_kind = gt.split('_')[0].lower()
            ok, _kind, err = cls.validate_panna(cleaned, expected_kind=expected_kind)
            if not ok:
                raise ValidationException(message=err)
            return cleaned
        if gt == 'HALF_SANGAM':
            parts = [p.strip() for p in cleaned.split('-')]
            if len(parts) != 2:
                raise ValidationException(message='Format must be Ank-Panna (e.g. 8-790).')
            first, second = parts
            ank_panna = bool(re.match(r'^\d$', first)) and cls.validate_panna(second)[0]
            panna_ank = cls.validate_panna(first)[0] and bool(re.match(r'^\d$', second))
            if not ank_panna and not panna_ank:
                raise ValidationException(
                    message='Enter valid Ank (0-9) and valid 3-digit Panna separated by "-".'
                )
            return f"{first}-{second}"
        if gt == 'FULL_SANGAM':
            parts = [p.strip() for p in cleaned.split('-')]
            if len(parts) != 2:
                raise ValidationException(message='Format must be OpenPanna-ClosePanna (e.g. 369-790).')
            ok0, _, err0 = cls.validate_panna(parts[0])
            if not ok0:
                raise ValidationException(message=f"Open Panna: {err0}")
            ok1, _, err1 = cls.validate_panna(parts[1])
            if not ok1:
                raise ValidationException(message=f"Close Panna: {err1}")
            return f"{parts[0]}-{parts[1]}"
        raise ValidationException(message=f"Unsupported Deluxe Matka game type '{game_type_id}'.")

    @classmethod
    def ensure_deluxe_market(cls) -> MatkaMarket:
        ensure_default_seed()
        market, created = MatkaMarket.objects.get_or_create(
            market_id=DELUXE_MARKET_ID,
            defaults={
                'name': DELUXE_MARKET_NAME,
                'open_time': '14:00',
                'close_time': '19:00',
                'status': MatkaMarket.Status.ACTIVE,
                'live_status': MatkaMarket.LiveStatus.LIVE_OPEN,
                'cutoff_minutes': 0,
                'min_bet': Decimal('10.00'),
                'max_bet': Decimal('50000.00'),
                'deluxe_rates': dict(DEFAULT_DELUXE_RATES_MAP),
                'current_result': '*** - ** - ***',
                'days_active': [0, 1, 2, 3, 4, 5, 6],
                'is_active': True,
            },
        )
        updated_fields = []
        current_rates = dict(market.deluxe_rates or {})
        for k, v in DEFAULT_DELUXE_RATES_MAP.items():
            if k not in current_rates:
                current_rates[k] = v
                updated_fields.append('deluxe_rates')
        if updated_fields and not created:
            market.deluxe_rates = current_rates
            market.save(update_fields=['deluxe_rates', 'updated_at'])
        return market

    @staticmethod
    def _is_holiday_on(date_iso: str) -> bool:
        return MatkaHoliday.objects.filter(
            date=date_iso,
            market_name__in=[DELUXE_MARKET_NAME, 'Deluxe Matka', 'All Markets'],
        ).exists()

    @staticmethod
    def _format_result(is_holiday: bool, open_panna: str, close_panna: str) -> str:
        if is_holiday:
            return '***_**_***'
        if open_panna and close_panna:
            return f"{open_panna}_{calc_ank(open_panna)}{calc_ank(close_panna)}_{close_panna}"
        if open_panna:
            return f"{open_panna}_{calc_ank(open_panna)}*_***"
        return '***_**_***'

    @classmethod
    def get_state(cls, now_override: Optional[datetime] = None) -> Dict[str, Any]:
        market = cls.ensure_deluxe_market()
        now_dt = _ist_now(now_override)
        today_str = now_dt.date().isoformat()
        is_holiday = cls._is_holiday_on(today_str)

        res_obj = (
            MatkaResult.objects.filter(market=market, result_date=today_str)
            .order_by('-declared_at')
            .first()
        )
        open_panna = (res_obj.open_pana or '') if (res_obj and not is_holiday) else ''
        close_panna = (res_obj.close_pana or '') if (res_obj and not is_holiday) else ''
        jodi = (
            f"{calc_ank(open_panna)}{calc_ank(close_panna)}"
            if (open_panna and close_panna)
            else None
        )

        rates_map = dict(DEFAULT_DELUXE_RATES_MAP)
        rates_map.update(market.deluxe_rates or {})
        rates = [
            {
                'id': d['id'],
                'label': d['label'],
                'multiplier': float(rates_map.get(d['id'], d['multiplier'])),
                'requiresSession': d['requires_session'],
            }
            for d in DELUXE_RATE_DEFS
        ]

        holiday_dates = list(
            MatkaHoliday.objects.filter(
                market_name__in=[DELUXE_MARKET_NAME, 'Deluxe Matka', 'All Markets']
            ).values_list('date', flat=True)
        )
        holiday_set = set(holiday_dates)

        declared_history: List[Dict[str, Any]] = []
        seen_dates = set()
        for r in MatkaResult.objects.filter(market=market).order_by('-result_date', '-declared_at')[:180]:
            if r.result_date in seen_dates:
                continue
            seen_dates.add(r.result_date)
            day_holiday = r.result_date in holiday_set
            declared_history.append({
                'date': r.result_date,
                'openPanna': None if day_holiday else (r.open_pana or None),
                'jodi': None if day_holiday else (r.jodi if (r.jodi and '*' not in r.jodi) else None),
                'closePanna': None if day_holiday else (r.close_pana or None),
                'isHoliday': day_holiday,
            })

        config = {
            'openCutoff': market.open_time,
            'closeCutoff': market.close_time,
            'minStake': float(market.min_bet),
            'maxStake': float(market.max_bet),
            'isHoliday': is_holiday,
            'openPanna': open_panna,
            'closePanna': close_panna,
        }

        return {
            'market': {
                'id': market.market_id,
                'name': market.name,
                'chartTitle': DELUXE_CHART_TITLE,
                'openCutoff': market.open_time,
                'closeCutoff': market.close_time,
                'minStake': float(market.min_bet),
                'maxStake': float(market.max_bet),
                'isHoliday': is_holiday,
            },
            'config': config,
            'rates': rates,
            'formattedResult': cls._format_result(is_holiday, open_panna, close_panna),
            'todayIso': today_str,
            'todayResult': {
                'date': today_str,
                'openPanna': open_panna or None,
                'jodi': jodi,
                'closePanna': close_panna or None,
                'isHoliday': is_holiday,
            },
            'declaredHistory': declared_history,
            'holidays': holiday_dates,
            'serverTime': now_dt.isoformat(),
        }

    @classmethod
    @transaction.atomic
    def update_settings(cls, payload: Dict[str, Any], now_override: Optional[datetime] = None) -> Dict[str, Any]:
        market = MatkaMarket.objects.select_for_update().get(id=cls.ensure_deluxe_market().id)
        data = payload or {}
        now_dt = _ist_now(now_override)
        today_str = now_dt.date().isoformat()
        update_fields = []

        open_cutoff = data.get('openCutoff', data.get('open_cutoff'))
        if open_cutoff is not None:
            open_str = str(open_cutoff).strip()
            if not re.match(r'^\d{2}:\d{2}$', open_str):
                raise ValidationException(message='openCutoff must be in HH:MM format.')
            market.open_time = open_str
            update_fields.append('open_time')

        close_cutoff = data.get('closeCutoff', data.get('close_cutoff'))
        if close_cutoff is not None:
            close_str = str(close_cutoff).strip()
            if not re.match(r'^\d{2}:\d{2}$', close_str):
                raise ValidationException(message='closeCutoff must be in HH:MM format.')
            market.close_time = close_str
            update_fields.append('close_time')

        min_stake_raw = data.get('minStake', data.get('min_stake'))
        max_stake_raw = data.get('maxStake', data.get('max_stake'))
        next_min = Decimal(str(min_stake_raw)) if min_stake_raw is not None else market.min_bet
        next_max = Decimal(str(max_stake_raw)) if max_stake_raw is not None else market.max_bet
        if min_stake_raw is not None or max_stake_raw is not None:
            if next_min <= Decimal('0') or next_max < next_min:
                raise ValidationException(message='Min Stake must be > 0 and <= Max Stake.')
            market.min_bet = next_min.quantize(Decimal('0.01'))
            market.max_bet = next_max.quantize(Decimal('0.01'))
            update_fields.extend(['min_bet', 'max_bet'])

        rates_payload = data.get('rates')
        if rates_payload is not None:
            next_rates = dict(DEFAULT_DELUXE_RATES_MAP)
            next_rates.update(market.deluxe_rates or {})
            if isinstance(rates_payload, list):
                for entry in rates_payload:
                    if not isinstance(entry, dict):
                        continue
                    rid = str(entry.get('id') or '').strip().upper()
                    if rid not in DELUXE_DEF_BY_ID:
                        continue
                    try:
                        mult = float(entry.get('multiplier'))
                    except (TypeError, ValueError):
                        raise ValidationException(message=f"Invalid multiplier for {rid}.")
                    if mult <= 0:
                        raise ValidationException(message=f"Multiplier for {rid} must be greater than 0.")
                    next_rates[rid] = int(mult) if float(mult).is_integer() else mult
            elif isinstance(rates_payload, dict):
                for rid, raw_mult in rates_payload.items():
                    key = str(rid).strip().upper()
                    if key not in DELUXE_DEF_BY_ID:
                        continue
                    try:
                        mult = float(raw_mult)
                    except (TypeError, ValueError):
                        raise ValidationException(message=f"Invalid multiplier for {key}.")
                    if mult <= 0:
                        raise ValidationException(message=f"Multiplier for {key} must be greater than 0.")
                    next_rates[key] = int(mult) if float(mult).is_integer() else mult
            market.deluxe_rates = next_rates
            update_fields.append('deluxe_rates')

        if 'isHoliday' in data or 'is_holiday' in data:
            is_hol = bool(data.get('isHoliday', data.get('is_holiday')))
            if is_hol:
                if not cls._is_holiday_on(today_str):
                    MatkaHoliday.objects.create(
                        holiday_id=f"HOL-{uuid.uuid4().hex[:5].upper()}",
                        date=today_str,
                        market_name=DELUXE_MARKET_NAME,
                        reason='Marked Holiday',
                        holiday_type='Full Day Close',
                    )
                market.live_status = MatkaMarket.LiveStatus.CLOSED
                market.status = MatkaMarket.Status.CLOSED
                update_fields.extend(['live_status', 'status'])
            else:
                MatkaHoliday.objects.filter(
                    date=today_str,
                    market_name__in=[DELUXE_MARKET_NAME, 'Deluxe Matka'],
                ).delete()
                res_obj = MatkaResult.objects.filter(market=market, result_date=today_str).first()
                if res_obj and res_obj.close_pana:
                    market.live_status = MatkaMarket.LiveStatus.CLOSED
                    market.status = MatkaMarket.Status.CLOSED
                elif res_obj and res_obj.open_pana:
                    market.live_status = MatkaMarket.LiveStatus.RESULT_AWAITED
                    market.status = MatkaMarket.Status.ACTIVE
                else:
                    market.live_status = MatkaMarket.LiveStatus.LIVE_OPEN
                    market.status = MatkaMarket.Status.ACTIVE
                update_fields.extend(['live_status', 'status'])

        if update_fields:
            update_fields.append('updated_at')
            market.save(update_fields=list(dict.fromkeys(update_fields)))

        return cls.get_state(now_override=now_dt)

    @classmethod
    @transaction.atomic
    def declare_result(
        cls,
        admin_user,
        stage: str,
        panna: str,
        result_date: Optional[str] = None,
        now_override: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        market = cls.ensure_deluxe_market()
        now_dt = _ist_now(now_override)
        rdate = (result_date or now_dt.date().isoformat()).strip()

        if cls._is_holiday_on(rdate):
            raise ValidationException(message='Cannot declare result on a marked Holiday.')

        st_upper = str(stage or '').strip().upper()
        if st_upper not in ('OPEN', 'CLOSE'):
            raise ValidationException(message="Stage must be 'OPEN' or 'CLOSE'.")

        cleaned = str(panna or '').strip()
        ok, _kind, err = cls.validate_panna(cleaned)
        if not ok:
            raise ValidationException(message=err)

        existing_res = (
            MatkaResult.objects.filter(market=market, result_date=rdate)
            .order_by('-declared_at')
            .first()
        )
        if st_upper == 'CLOSE':
            if not existing_res or not existing_res.open_pana:
                raise ValidationException(message='Declare Open Panna before declaring Close Panna.')
            decl = MatkaService.declare_result(
                admin_user=admin_user,
                market_id=DELUXE_MARKET_ID,
                open_pana=existing_res.open_pana,
                close_pana=cleaned,
                stage='close_only',
                result_date=rdate,
            )
        else:
            decl = MatkaService.declare_result(
                admin_user=admin_user,
                market_id=DELUXE_MARKET_ID,
                open_pana=cleaned,
                stage='open_only',
                result_date=rdate,
            )

        state = cls.get_state(now_override=now_dt)
        state['derivedResult'] = decl['derivedResult']
        state['settlementSummary'] = decl['settlement']
        return state

    @staticmethod
    def _hhmm_to_minutes(hhmm: str) -> int:
        try:
            h_s, m_s = str(hhmm or '00:00').split(':')[:2]
            return int(h_s) * 60 + int(m_s)
        except (TypeError, ValueError):
            return 0

    @classmethod
    @transaction.atomic
    def place_bets(
        cls,
        user,
        items: List[Dict[str, Any]],
        idempotency_key: Optional[str] = None,
        now_override: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        market = cls.ensure_deluxe_market()
        now_dt = _ist_now(now_override)
        today_str = now_dt.date().isoformat()

        if idempotency_key:
            existing = list(
                MatkaBet.objects.filter(
                    user=user,
                    market=market,
                    idempotency_key__startswith=f"{idempotency_key}::",
                ).order_by('id')
            )
            if existing:
                wallet = WalletService.get_or_create_wallet(user)
                return {
                    'placedBets': [cls.serialize_user_bet(b) for b in existing],
                    'bets': cls.get_user_bets(user),
                    'newBalance': float(wallet.available_coins),
                    'duplicate_prevented': True,
                }

        if cls._is_holiday_on(today_str):
            raise ValidationException(message='DELUXE MATKA is closed today (Holiday).')

        if not items or not isinstance(items, list):
            raise ValidationException(message='At least one bet slip item is required.')

        today_res = (
            MatkaResult.objects.filter(market=market, result_date=today_str)
            .order_by('-declared_at')
            .first()
        )
        now_mins = now_dt.hour * 60 + now_dt.minute
        open_cutoff_mins = cls._hhmm_to_minutes(market.open_time)
        close_cutoff_mins = cls._hhmm_to_minutes(market.close_time)

        rates_map = dict(DEFAULT_DELUXE_RATES_MAP)
        rates_map.update(market.deluxe_rates or {})

        normalized_items = []
        total_slip_coins = Decimal('0.00')

        for raw_item in items:
            if not isinstance(raw_item, dict):
                raise ValidationException(message='Invalid bet slip item.')
            gt = str(raw_item.get('gameType') or raw_item.get('game_type') or '').strip().upper()
            if gt not in DELUXE_DEF_BY_ID:
                raise ValidationException(message=f"Unsupported Deluxe Matka game type '{gt}'.")
            defn = DELUXE_DEF_BY_ID[gt]

            if defn['requires_session']:
                sess = str(raw_item.get('session') or 'OPEN').strip().upper()
                if sess not in ('OPEN', 'CLOSE'):
                    raise ValidationException(message=f"Invalid session '{sess}' for {defn['label']}.")
            else:
                sess = 'FULL'

            if sess in ('OPEN', 'FULL'):
                if today_res and today_res.open_pana:
                    raise ValidationException(message='Betting closed: Open result has already been declared.')
                if now_mins >= open_cutoff_mins:
                    raise ValidationException(
                        message=f"Betting closed for {sess} session (cut-off {market.open_time})."
                    )
            else:
                if today_res and today_res.close_pana:
                    raise ValidationException(message='Betting closed: Close result has already been declared.')
                if now_mins >= close_cutoff_mins:
                    raise ValidationException(
                        message=f"Betting closed for CLOSE session (cut-off {market.close_time})."
                    )

            try:
                stake = Decimal(str(raw_item.get('stake') or raw_item.get('amountPerNumber') or 0))
            except Exception:
                raise ValidationException(message='Invalid bet stake.')
            if stake < market.min_bet or stake > market.max_bet:
                raise ValidationException(
                    message=f"Stake must be between {int(market.min_bet)} and {int(market.max_bet)} Coins."
                )

            norm_number = cls.validate_bet_number(gt, str(raw_item.get('number') or ''))
            mult = Decimal(str(rates_map.get(gt, defn['multiplier'])))

            # Ensure MatkaRate row exists for compatibility with settlement reports.
            MatkaRate.objects.get_or_create(
                game_type_id=defn['backend_type'],
                defaults={
                    'game_type_name': defn['label'],
                    'payout_multiplier': mult,
                    'payout_ratio': f"1:{mult}",
                    'min_bet': market.min_bet,
                    'max_bet': market.max_bet,
                },
            )

            normalized_items.append({
                'defn': defn,
                'session': sess,
                'number': norm_number,
                'stake': stake.quantize(Decimal('0.01')),
                'multiplier': mult,
            })
            total_slip_coins += stake.quantize(Decimal('0.01'))

        batch_ref = f"DMX-{now_dt.strftime('%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
        wallet, _tx = WalletService.debit_coins(
            user=user,
            amount=total_slip_coins,
            category=WalletTransaction.Category.GAME_BET,
            reference_id=batch_ref,
            description=f"{DELUXE_MARKET_NAME} ({len(normalized_items)} bet(s))",
        )

        created_bets: List[MatkaBet] = []
        for idx, item in enumerate(normalized_items):
            defn = item['defn']
            bet_id = f"DBET-{now_dt.strftime('%m%d%H%M')}-{uuid.uuid4().hex[:5].upper()}"
            idem = f"{idempotency_key}::{idx}" if idempotency_key else None
            bet_obj = MatkaBet.objects.create(
                bet_id=bet_id,
                user=user,
                market=market,
                game_type=defn['backend_type'],
                game_type_name=defn['label'],
                session=item['session'],
                numbers=[item['number']],
                amount_per_number=item['stake'],
                total_amount=item['stake'],
                payout_multiplier=item['multiplier'],
                potential_win=(item['stake'] * item['multiplier']).quantize(
                    Decimal('0.01'), rounding=ROUND_HALF_UP
                ),
                status=MatkaBet.Status.PENDING,
                idempotency_key=idem,
            )
            created_bets.append(bet_obj)

        return {
            'placedBets': [cls.serialize_user_bet(b) for b in created_bets],
            'bets': cls.get_user_bets(user),
            'newBalance': float(wallet.available_coins),
        }

    @staticmethod
    def serialize_user_bet(b: MatkaBet) -> Dict[str, Any]:
        defn = BACKEND_TO_DELUXE_DEF.get(b.game_type)
        deluxe_type = defn['id'] if defn else b.game_type.upper()
        created_ist = _ist_now(b.created_at) if b.created_at else _ist_now()
        nums = b.numbers or []
        return {
            'id': b.bet_id,
            'marketId': b.market.market_id,
            'marketName': b.market.name,
            'date': created_ist.date().isoformat(),
            'gameType': deluxe_type,
            'gameTypeLabel': defn['label'] if defn else b.game_type_name,
            'session': b.session,
            'number': nums[0] if len(nums) == 1 else ', '.join(str(x) for x in nums),
            'stake': float(b.total_amount),
            'multiplier': float(b.payout_multiplier),
            'status': b.status,
            'payout': float(b.won_amount),
            'createdAt': b.created_at.isoformat() if b.created_at else '',
        }

    @classmethod
    def get_user_bets(cls, user) -> List[Dict[str, Any]]:
        market = cls.ensure_deluxe_market()
        qs = (
            MatkaBet.objects.filter(user=user, market=market)
            .select_related('user', 'market')
            .order_by('-created_at')[:100]
        )
        return [cls.serialize_user_bet(b) for b in qs]

    @classmethod
    def get_admin_history(
        cls,
        page: int = 1,
        page_size: int = 100,
        status_filter: str = '',
        session_filter: str = '',
        search: str = '',
    ) -> Dict[str, Any]:
        market = cls.ensure_deluxe_market()
        qs = (
            MatkaBet.objects.filter(market=market)
            .select_related('user', 'market')
            .order_by('-created_at')
        )
        if status_filter and status_filter.upper() in ('PENDING', 'WON', 'LOST', 'CANCELLED'):
            qs = qs.filter(status=status_filter.upper())
        if session_filter and session_filter.upper() in ('OPEN', 'CLOSE', 'FULL'):
            qs = qs.filter(session=session_filter.upper())
        if search:
            qs = qs.filter(
                Q(bet_id__icontains=search)
                | Q(user__username__icontains=search)
                | Q(game_type_name__icontains=search)
            )

        total_count = qs.count()
        safe_page_size = max(1, min(int(page_size or 100), 500))
        total_pages = max(1, (total_count + safe_page_size - 1) // safe_page_size)
        safe_page = max(1, min(int(page or 1), total_pages))
        offset = (safe_page - 1) * safe_page_size

        rows = []
        for b in qs[offset:offset + safe_page_size]:
            defn = BACKEND_TO_DELUXE_DEF.get(b.game_type)
            created_ist = _ist_now(b.created_at) if b.created_at else _ist_now()
            nums = b.numbers or []
            rows.append({
                'id': b.bet_id,
                'date': created_ist.date().isoformat(),
                'user': b.user.username if b.user_id else 'unknown',
                'gameType': defn['label'] if defn else b.game_type_name,
                'session': b.session,
                'number': nums[0] if len(nums) == 1 else ', '.join(str(x) for x in nums),
                'stake': float(b.total_amount),
                'payout': float(b.won_amount),
                'status': b.status,
            })

        return {
            'rows': rows,
            'count': total_count,
            'page': safe_page,
            'pageSize': safe_page_size,
            'totalPages': total_pages,
        }

