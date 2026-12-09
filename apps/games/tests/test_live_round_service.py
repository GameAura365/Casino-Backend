"""Tests for the shared 20s / 25s / 30s casino round cycle."""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from core.exceptions import ValidationException
from apps.games.models import LiveGameRound
from apps.games.services.live_round_service import LiveRoundService


class LiveRoundCycleTests(TestCase):
    def setUp(self):
        self.t0 = timezone.now().replace(microsecond=0)

    def test_deal_now_opens_round_and_late_join_reuses_it(self):
        """Everyone pressing Deal Now inside the 20s window joins one round."""
        first = LiveRoundService.open_or_join('ANDHRA_BHAR', now=self.t0)
        second = LiveRoundService.open_or_join(
            'ANDHRA_BHAR', now=self.t0 + timedelta(seconds=10)
        )

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.status, LiveGameRound.Status.BETTING_OPEN)
        self.assertEqual(
            (first.betting_closes_at - first.betting_started_at).total_seconds(), 20
        )
        self.assertEqual(
            (first.declaration_deadline - first.betting_started_at).total_seconds(), 25
        )
        self.assertEqual(
            (first.round_ends_at - first.betting_started_at).total_seconds(), 30
        )

    def test_betting_closed_after_20s_rejects_join(self):
        """Between t=20 and t=25 no new bets can join the same round."""
        LiveRoundService.open_or_join('LUCKY_7', now=self.t0)

        with self.assertRaises(ValidationException):
            LiveRoundService.open_or_join(
                'LUCKY_7', now=self.t0 + timedelta(seconds=21)
            )

    def test_expired_empty_round_is_settled_and_next_deal_opens_new_round(self):
        """A stale round never blocks the next Deal Now after t=25."""
        first = LiveRoundService.open_or_join('ANDHRA_BHAR', now=self.t0)

        settled = LiveRoundService.settle_if_due(
            'ANDHRA_BHAR', now=self.t0 + timedelta(seconds=26)
        )
        self.assertEqual(settled, 1)
        first.refresh_from_db()
        self.assertEqual(first.status, LiveGameRound.Status.CANCELLED)

        second = LiveRoundService.open_or_join(
            'ANDHRA_BHAR', now=self.t0 + timedelta(seconds=26)
        )
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(second.status, LiveGameRound.Status.BETTING_OPEN)

    def test_open_or_join_self_heals_expired_round(self):
        """If nobody polled, Deal Now still settles the stale round first."""
        first = LiveRoundService.open_or_join('LUCKY_7', now=self.t0)
        # Jump past the declaration deadline without any intermediate polling.
        second = LiveRoundService.open_or_join(
            'LUCKY_7', now=self.t0 + timedelta(seconds=31)
        )

        self.assertNotEqual(first.pk, second.pk)
        first.refresh_from_db()
        self.assertEqual(first.status, LiveGameRound.Status.CANCELLED)
        self.assertEqual(second.status, LiveGameRound.Status.BETTING_OPEN)


class LeastTotalSideTests(TestCase):
    def test_lowest_total_stake_wins(self):
        winner = LiveGameRound.pick_least_total_side(
            {'ANDHRA': 500, 'BHAR': 120}, {'ANDHRA': 3, 'BHAR': 1}
        )
        self.assertEqual(winner, 'BHAR')

    def test_zero_stake_side_never_wins(self):
        winner = LiveGameRound.pick_least_total_side({'ANDHRA': 500, 'BHAR': 0})
        self.assertEqual(winner, 'ANDHRA')

    def test_tie_breaks_on_fewest_bets_then_name(self):
        self.assertEqual(
            LiveGameRound.pick_least_total_side(
                {'ANDHRA': 100, 'BHAR': 100}, {'ANDHRA': 2, 'BHAR': 1}
            ),
            'BHAR',
        )
        self.assertEqual(
            LiveGameRound.pick_least_total_side(
                {'ANDHRA': 100, 'BHAR': 100}, {'ANDHRA': 1, 'BHAR': 1}
            ),
            'ANDHRA',
        )

    def test_no_bets_returns_empty(self):
        self.assertEqual(LiveGameRound.pick_least_total_side({}), '')
        self.assertEqual(
            LiveGameRound.pick_least_total_side({'ANDHRA': 0, 'BHAR': 0}), ''
        )
