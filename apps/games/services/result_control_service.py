"""
Unified Game Result Control Service:
1. Default 10-Round Bot/User Win Pattern:
   Round 1: BOT
   Round 2: USER
   Round 3: USER
   Round 4: BOT
   Round 5: BOT
   Round 6: BOT
   Round 7: USER
   Round 8: USER
   Round 9: BOT
   Round 10: BOT
   (Repeats every 10 rounds)

2. Rummy-Only 3-Round Bot/User Win Pattern (2 times BOT win, 1 time USER win):
   Round 1: BOT
   Round 2: BOT
   Round 3: USER
   (Repeats every 3 rounds)

3. 15-Second Admin Result Override Window:
   When a user places a bet / clicks Deal Now, a 15-second window opens.
   Admin can declare the winning side via /api/admin/live-rounds/declare/.
   If Admin declared a result, that result is used; otherwise the configured pattern applies.
"""
import logging
import random
from datetime import timedelta
from decimal import Decimal
from typing import List, Optional, Tuple
from django.db import transaction
from django.utils import timezone
from apps.games.models import AdminRoundOverride, GamePatternCounter

logger = logging.getLogger(__name__)

# 1:BOT, 2:USER, 3:USER, 4:BOT, 5:BOT, 6:BOT, 7:USER, 8:USER, 9:BOT, 10:BOT
ROUND_WIN_PATTERN: Tuple[str, ...] = (
    'BOT', 'USER', 'USER', 'BOT', 'BOT',
    'BOT', 'USER', 'USER', 'BOT', 'BOT',
)

# Rummy-only pattern: 2 times BOT win, 1 time USER win (repeats every 3 rounds).
RUMMY_WIN_PATTERN: Tuple[str, ...] = ('BOT', 'BOT', 'USER')

GAME_WIN_PATTERNS = {
    'RUMMY': RUMMY_WIN_PATTERN,
}

ADMIN_WINDOW_SECONDS = 15

GAME_VALID_SIDES = {
    'DRAGON_TIGER': ('DRAGON', 'TIGER', 'TIE'),
    'ANDHRA_BHAR': ('ANDHRA', 'BHAR'),
    'LUCKY_7': ('BELOW_7', 'EXACT_7', 'ABOVE_7'),
    'TEENPATTI': ('USER', 'BOT'),
    'RUMMY': ('USER', 'BOT'),
}


class GameResultControlService:
    """Manages 15s Admin overrides and the 10-round Bot/User win cycle across all games."""

    @classmethod
    def register_pending_round(
        cls,
        game_type: str,
        round_id: str,
        user=None,
        user_selection: str = '',
        bet_amount: Decimal = Decimal('0.00'),
        window_seconds: int = ADMIN_WINDOW_SECONDS,
    ) -> AdminRoundOverride:
        now = timezone.now()
        expires_at = now + timedelta(seconds=window_seconds)
        gt = game_type.strip().upper()
        rid = str(round_id)

        obj, created = AdminRoundOverride.objects.get_or_create(
            game_type=gt,
            round_id=rid,
            defaults={
                'user': user,
                'user_selection': (user_selection or '').strip().upper(),
                'bet_amount': Decimal(str(bet_amount or 0)),
                'window_expires_at': expires_at,
                'status': AdminRoundOverride.Status.PENDING,
            },
        )
        if not created and obj.status == AdminRoundOverride.Status.PENDING:
            if user and not obj.user_id:
                obj.user = user
            if user_selection:
                obj.user_selection = user_selection.strip().upper()
            if bet_amount:
                obj.bet_amount = Decimal(str(bet_amount))
            obj.window_expires_at = expires_at
            obj.save(update_fields=['user', 'user_selection', 'bet_amount', 'window_expires_at', 'updated_at'])
        return obj

    @classmethod
    @transaction.atomic
    def admin_declare_result(
        cls,
        admin_user,
        game_type: str,
        round_id: str,
        winning_side: str,
    ) -> AdminRoundOverride:
        gt = game_type.strip().upper()
        rid = str(round_id)
        side = winning_side.strip().upper()

        valid_sides = GAME_VALID_SIDES.get(gt)
        if not valid_sides:
            raise ValueError(f"Unsupported game_type '{game_type}'. Valid: {', '.join(GAME_VALID_SIDES.keys())}")
        if side not in valid_sides:
            raise ValueError(f"Invalid winning_side '{winning_side}' for {gt}. Valid: {', '.join(valid_sides)}")

        obj = AdminRoundOverride.objects.select_for_update().filter(game_type=gt, round_id=rid).first()
        if not obj:
            obj = AdminRoundOverride.objects.create(
                game_type=gt,
                round_id=rid,
                window_expires_at=timezone.now() + timedelta(seconds=ADMIN_WINDOW_SECONDS),
                status=AdminRoundOverride.Status.PENDING,
            )

        if obj.status == AdminRoundOverride.Status.SETTLED:
            raise ValueError(f"Round {gt} #{rid} is already settled.")
        if obj.admin_result:
            raise ValueError(f"Result '{obj.admin_result}' has already been declared for {gt} #{rid}.")
        if obj.window_expires_at and timezone.now() > obj.window_expires_at:
            raise ValueError(f"Result declaration window has closed for {gt} #{rid}.")

        obj.admin_result = side
        obj.declared_by = admin_user
        obj.outcome_source = 'ADMIN'
        obj.status = AdminRoundOverride.Status.DECLARED
        obj.save(update_fields=['admin_result', 'declared_by', 'outcome_source', 'status', 'updated_at'])
        return obj

    @classmethod
    def get_win_pattern(cls, game_type: str) -> Tuple[str, ...]:
        """Return the configured Bot/User win cycle for ``game_type``."""
        gt = (game_type or '').strip().upper()
        return GAME_WIN_PATTERNS.get(gt, ROUND_WIN_PATTERN)

    @classmethod
    def peek_next_pattern_outcome(cls, game_type: str) -> Tuple[str, int]:
        """Return the next ('BOT'|'USER', 1-based round_number) without incrementing."""
        gt = game_type.strip().upper()
        pattern = cls.get_win_pattern(gt)
        counter = GamePatternCounter.objects.filter(game_type=gt).first()
        current_count = counter.round_counter if counter else 0
        idx = current_count % len(pattern)
        return pattern[idx], current_count + 1

    @classmethod
    @transaction.atomic
    def next_pattern_outcome(cls, game_type: str) -> Tuple[str, int]:
        """Advance and return ('BOT'|'USER', 1-based round_number) for the game's win cycle."""
        gt = game_type.strip().upper()
        pattern = cls.get_win_pattern(gt)
        counter, _ = GamePatternCounter.objects.select_for_update().get_or_create(
            game_type=gt,
            defaults={'round_counter': 0},
        )
        idx = counter.round_counter % len(pattern)
        outcome = pattern[idx]
        counter.round_counter += 1
        counter.save(update_fields=['round_counter', 'updated_at'])
        cycle_round = idx + 1
        logger.info(
            "[GAME-PATTERN] game=%s round=%d/%d winner=%s (total_rounds=%d)",
            gt, cycle_round, len(pattern), outcome, counter.round_counter,
        )
        return outcome, counter.round_counter

    @classmethod
    @transaction.atomic
    def resolve_round_outcome(
        cls,
        game_type: str,
        round_id: str,
        user_selection: str,
        all_sides: List[str],
        losing_sides: Optional[List[str]] = None,
    ) -> Tuple[str, str]:
        """
        Resolve winning side for a round:
        1. If Admin declared `admin_result`, return (admin_result, 'ADMIN').
        2. Otherwise advance the 10-round Bot/User pattern:
           - 'USER' -> user's selected side wins
           - 'BOT'  -> a non-user side wins
        Returns: (winning_side, outcome_tag)
        """
        gt = game_type.strip().upper()
        rid = str(round_id)
        sel = (user_selection or '').strip().upper()

        override = AdminRoundOverride.objects.select_for_update().filter(game_type=gt, round_id=rid).first()
        if override and override.admin_result:
            winning_side = override.admin_result
            override.resolved_result = winning_side
            override.outcome_source = 'ADMIN'
            override.status = AdminRoundOverride.Status.SETTLED
            override.save(update_fields=['resolved_result', 'outcome_source', 'status', 'updated_at'])
            return winning_side, 'ADMIN'

        winner_role, _round_num = cls.next_pattern_outcome(gt)
        if winner_role == 'USER' and sel in all_sides:
            winning_side = sel
        else:
            pool = [s for s in (losing_sides or all_sides) if s != sel]
            winning_side = random.choice(pool) if pool else random.choice(all_sides)

        if override:
            override.resolved_result = winning_side
            override.outcome_source = f"PATTERN_{winner_role}"
            override.status = AdminRoundOverride.Status.SETTLED
            override.save(update_fields=['resolved_result', 'outcome_source', 'status', 'updated_at'])

        return winning_side, winner_role

    @staticmethod
    def list_live_rounds(limit: int = 50) -> list:
        now = timezone.now()
        qs = (
            AdminRoundOverride.objects
            .select_related('user', 'declared_by')
            .filter(status__in=[AdminRoundOverride.Status.PENDING, AdminRoundOverride.Status.DECLARED])
            .order_by('-created_at')[:limit]
        )
        rows = []
        for obj in qs:
            rem = max(0, int((obj.window_expires_at - now).total_seconds()))
            rows.append({
                'id': obj.id,
                'game_type': obj.game_type,
                'round_id': obj.round_id,
                'user_id': obj.user_id,
                'username': obj.user.username if obj.user else None,
                'user_selection': obj.user_selection,
                'bet_amount': float(obj.bet_amount),
                'admin_result': obj.admin_result or None,
                'status': obj.status,
                'remaining_seconds': rem,
                'valid_sides': list(GAME_VALID_SIDES.get(obj.game_type, ())),
                'window_expires_at': obj.window_expires_at.isoformat(),
                'created_at': obj.created_at.isoformat(),
            })
        return rows
