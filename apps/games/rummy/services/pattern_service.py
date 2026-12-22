"""Rummy-only 3-round win schedule (2 times BOT win, 1 time USER win).

Tracks and exposes the scheduled winner for each Rummy session using
``GameResultControlService`` (``GamePatternCounter(game_type='RUMMY')``) and
honors any live 15s ``AdminRoundOverride`` declared by an admin.
"""
from decimal import Decimal
from typing import Optional
from django.db import transaction

from apps.games.models import AdminRoundOverride
from apps.games.rummy.models import RummyGameSession
from apps.games.services.result_control_service import (
    GameResultControlService,
    RUMMY_WIN_PATTERN,
)


class RummyPatternService:
    """Assigns and resolves the 2-BOT / 1-USER round cycle for Rummy only."""

    GAME_TYPE = 'RUMMY'
    RULE_NAME = '2_BOT_1_USER'
    BOT_WINNERS = ('chirag', 'kishor', 'gurumurth')

    @classmethod
    def _build_plan(cls, outcome: str, round_number: int, source: Optional[str] = None) -> dict:
        cycle_length = len(RUMMY_WIN_PATTERN)
        zero_idx = max(0, int(round_number) - 1)
        cycle_position = (zero_idx % cycle_length) + 1
        # Advance bot selection on BOT rounds only (2 bot rounds per 3-round cycle).
        bot_slot_index = (zero_idx // cycle_length) * 2 + (zero_idx % cycle_length)
        bot_key = cls.BOT_WINNERS[bot_slot_index % len(cls.BOT_WINNERS)] if outcome == 'BOT' else None
        return {
            'winner': 'bot' if outcome == 'BOT' else 'user',
            'scheduled_winner': outcome,
            'bot': bot_key,
            'pattern_round': int(round_number),
            'cycle_position': cycle_position,
            'cycle_length': cycle_length,
            'pattern': list(RUMMY_WIN_PATTERN),
            'rule': cls.RULE_NAME,
            'source': source or f'PATTERN_{outcome}',
        }

    @classmethod
    @transaction.atomic
    def assign_round_plan(
        cls,
        game: RummyGameSession,
        user=None,
        bet_amount: Decimal = Decimal('0.00'),
    ) -> dict:
        """Assign and persist the Rummy 2-BOT-1-USER plan once per ``game.id``."""
        locked_game = RummyGameSession.objects.select_for_update().get(id=game.id)
        existing_payload = dict(locked_game.result_payload or {})
        existing_plan = existing_payload.get('match_plan')

        if isinstance(existing_plan, dict) and existing_plan.get('scheduled_winner'):
            effective = cls.get_round_plan(locked_game)
            game.result_payload = locked_game.result_payload
            return effective

        outcome, round_number = GameResultControlService.next_pattern_outcome(cls.GAME_TYPE)
        GameResultControlService.register_pending_round(
            game_type=cls.GAME_TYPE,
            round_id=str(locked_game.id),
            user=user,
            user_selection='USER',
            bet_amount=bet_amount,
        )

        plan = cls._build_plan(outcome, round_number)
        existing_payload['match_plan'] = plan
        existing_payload['scheduled_winner'] = outcome
        locked_game.result_payload = existing_payload
        locked_game.save(update_fields=['result_payload', 'updated_at'])
        game.result_payload = existing_payload
        return cls.get_round_plan(locked_game)

    @classmethod
    def get_round_plan(cls, game: RummyGameSession) -> dict:
        """Return the effective match plan for ``game``, checking Admin overrides."""
        payload = game.result_payload or {}
        plan = dict(payload.get('match_plan') or {})
        override = (
            AdminRoundOverride.objects
            .filter(game_type=cls.GAME_TYPE, round_id=str(game.id))
            .first()
        )
        if override and override.admin_result in ('USER', 'BOT'):
            round_number = int(plan.get('pattern_round') or 1)
            overridden = cls._build_plan(override.admin_result, round_number, source='ADMIN')
            if plan.get('bot') and overridden['scheduled_winner'] == 'BOT':
                overridden['bot'] = plan['bot']
            return overridden

        if plan.get('scheduled_winner'):
            return plan

        next_outcome, next_round = GameResultControlService.peek_next_pattern_outcome(cls.GAME_TYPE)
        return cls._build_plan(next_outcome, next_round, source=f'PREVIEW_{next_outcome}')

    @classmethod
    def preview_next_plan(cls) -> dict:
        """Non-mutating preview of the upcoming Rummy 2-BOT-1-USER round."""
        outcome, round_number = GameResultControlService.peek_next_pattern_outcome(cls.GAME_TYPE)
        return cls._build_plan(outcome, round_number, source=f'PREVIEW_{outcome}')

    @classmethod
    def mark_settled(cls, game: RummyGameSession, winner_role: str) -> None:
        """Mark any AdminRoundOverride entry for this Rummy game as settled."""
        role = 'USER' if str(winner_role).upper() == 'USER' else 'BOT'
        override = (
            AdminRoundOverride.objects
            .select_for_update()
            .filter(game_type=cls.GAME_TYPE, round_id=str(game.id))
            .first()
        )
        if override is None:
            return
        if override.admin_result:
            override.resolved_result = override.admin_result
            override.outcome_source = 'ADMIN'
        else:
            override.resolved_result = role
            override.outcome_source = f'PATTERN_{role}'
        override.status = AdminRoundOverride.Status.SETTLED
        override.save(update_fields=['resolved_result', 'outcome_source', 'status', 'updated_at'])

