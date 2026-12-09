"""Tests for the shared 20s / 15s / 35s casino round cycle."""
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
            (first.declaration_deadline - first.betting_started_at).total_seconds(), 35
        )
        self.assertEqual(
            (first.round_ends_at - first.betting_started_at).total_seconds(), 35
        )

    def test_can_declare_only_between_20s_and_35s(self):
        """Declaration window opens after 20s betting closes and ends at 35s."""
        lr = LiveRoundService.open_or_join('DRAGON_TIGER', now=self.t0)
        early = lr.get_timer_state(now=self.t0 + timedelta(seconds=10))
        self.assertTrue(early['betting_open'])
        self.assertFalse(early['can_declare'])

        decl_open = lr.get_timer_state(now=self.t0 + timedelta(seconds=21))
        self.assertFalse(decl_open['betting_open'])
        self.assertTrue(decl_open['can_declare'])
        self.assertEqual(decl_open['declaration_remaining_seconds'], 14)

        snap_open = LiveRoundService.snapshot('DRAGON_TIGER', now=self.t0 + timedelta(seconds=5))
        self.assertTrue(snap_open['betting_open'])
        self.assertFalse(snap_open['betting_closed'])

        snap_closed = LiveRoundService.snapshot('DRAGON_TIGER', now=self.t0 + timedelta(seconds=21))
        self.assertFalse(snap_closed['betting_open'])
        self.assertFalse(snap_closed['betting_closed'])

        resp = self.client.get('/api/games/live-status/DRAGON_TIGER/')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('betting_closed', resp.data['data'])

    def test_after_20s_opens_new_round_while_previous_enters_declaration(self):
        """After t=20s, previous round stays in 15s declaration and a new 20s round opens."""
        first = LiveRoundService.open_or_join('LUCKY_7', now=self.t0)

        second = LiveRoundService.open_or_join(
            'LUCKY_7', now=self.t0 + timedelta(seconds=21)
        )
        self.assertNotEqual(first.pk, second.pk)
        first.refresh_from_db()
        self.assertEqual(first.status, LiveGameRound.Status.DECLARATION)
        self.assertEqual(second.status, LiveGameRound.Status.BETTING_OPEN)
        # Manager panel prioritizes the declaring round before the new betting round.
        mgr_active = LiveRoundService.current_round('LUCKY_7', now=self.t0 + timedelta(seconds=21))
        self.assertEqual(mgr_active.pk, first.pk)

    def test_expired_empty_round_is_settled_and_next_deal_opens_new_round(self):
        """A stale round never blocks the next Deal Now after t=35."""
        first = LiveRoundService.open_or_join('ANDHRA_BHAR', now=self.t0)

        settled = LiveRoundService.settle_if_due(
            'ANDHRA_BHAR', now=self.t0 + timedelta(seconds=36)
        )
        self.assertEqual(settled, 1)
        first.refresh_from_db()
        self.assertEqual(first.status, LiveGameRound.Status.CANCELLED)

        second = LiveRoundService.open_or_join(
            'ANDHRA_BHAR', now=self.t0 + timedelta(seconds=36)
        )
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(second.status, LiveGameRound.Status.BETTING_OPEN)

    def test_open_or_join_self_heals_expired_round(self):
        """If nobody polled, Deal Now still settles the stale round first."""
        first = LiveRoundService.open_or_join('LUCKY_7', now=self.t0)
        # Jump past the declaration deadline without any intermediate polling.
        second = LiveRoundService.open_or_join(
            'LUCKY_7', now=self.t0 + timedelta(seconds=36)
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

    def test_zero_stake_side_wins_against_nonzero_side(self):
        winner = LiveGameRound.pick_least_total_side({'ANDHRA': 500, 'BHAR': 0})
        self.assertEqual(winner, 'BHAR')
        winner2 = LiveGameRound.pick_least_total_side({'BHAR': 50}, game_type='ANDHRA_BHAR')
        self.assertEqual(winner2, 'ANDHRA')
        winner3 = LiveGameRound.pick_least_total_side({'DRAGON': 100}, game_type='DRAGON_TIGER')
        self.assertEqual(winner3, 'TIGER')
        winner4 = LiveGameRound.pick_least_total_side({'BELOW_7': 50}, game_type='LUCKY_7')
        self.assertEqual(winner4, 'ABOVE_7')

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


class LiveUpdateBetTests(TestCase):
    """Verify players can add/change bet value and selection inside the 20s window, not after."""

    def setUp(self):
        from decimal import Decimal
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient
        from apps.wallet.services.wallet_service import WalletService

        User = get_user_model()
        self.user = User.objects.create_user(
            username='upd_bet_user',
            email='upd_bet_user@example.com',
            phone='9888777666',
            password='Password@123',
            role='USER',
        )
        self.wallet, _ = WalletService.credit_coins(
            user=self.user,
            amount=Decimal('1000.00'),
            description="Initial balance",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_dragon_tiger_update_bet_during_window_and_lock_after_20s(self):
        enter = self.client.post('/api/v1/dragon-tiger/enter-room/', {}, format='json').data['data']
        c = self.client.post('/api/v1/dragon-tiger/confirm-bet/', {
            'room_id': enter['room_id'],
            'round_id': enter['round_id'],
            'selection': 'DRAGON',
            'bet_amount': 100,
        }, format='json').data['data']
        self.assertEqual(c['wallet_balance'], 900.0)

        # Increase bet 100 -> 250 inside 20s window
        u1 = self.client.post('/api/v1/dragon-tiger/update-bet/', {
            'room_id': c['room_id'],
            'round_id': c['round_id'],
            'selection': 'DRAGON',
            'bet_amount': 250,
        }, format='json')
        self.assertEqual(u1.status_code, 200)
        self.assertEqual(u1.data['data']['wallet_balance'], 750.0)

        # Decrease bet 250 -> 50 inside 20s window (refunds 200)
        u2 = self.client.post('/api/v1/dragon-tiger/update-bet/', {
            'room_id': c['room_id'],
            'round_id': c['round_id'],
            'selection': 'DRAGON',
            'bet_amount': 50,
        }, format='json')
        self.assertEqual(u2.status_code, 200)
        self.assertEqual(u2.data['data']['wallet_balance'], 950.0)

        # Close 20s betting window -> update rejected
        LiveGameRound.objects.filter(round_id=c['live_round_id']).update(
            betting_closes_at=timezone.now() - timedelta(seconds=1)
        )
        u3 = self.client.post('/api/v1/dragon-tiger/update-bet/', {
            'room_id': c['room_id'],
            'round_id': c['round_id'],
            'selection': 'DRAGON',
            'bet_amount': 150,
        }, format='json')
        self.assertEqual(u3.status_code, 400)

    def test_andhar_bahar_update_bet_during_window_and_lock_after_20s(self):
        c = self.client.post('/api/v1/andhra-bhar/create/', {
            'selection': 'ANDHRA',
            'betAmount': 100,
        }, format='json').data['data']
        self.assertEqual(c['walletBalance'], 900.0)

        u1 = self.client.post(f"/api/v1/andhra-bhar/{c['gameId']}/update-bet/", {
            'selection': 'BHAR',
            'betAmount': 200,
        }, format='json')
        self.assertEqual(u1.status_code, 200)
        self.assertEqual(u1.data['data']['selection'], 'BHAR')
        self.assertEqual(u1.data['data']['betAmount'], 200.0)
        self.assertEqual(u1.data['data']['walletBalance'], 800.0)

        LiveGameRound.objects.filter(round_id=c['roundId']).update(
            betting_closes_at=timezone.now() - timedelta(seconds=1)
        )
        u2 = self.client.post(f"/api/v1/andhra-bhar/{c['gameId']}/update-bet/", {
            'selection': 'ANDHRA',
            'betAmount': 50,
        }, format='json')
        self.assertEqual(u2.status_code, 400)

    def test_lucky_7_update_bet_during_window_and_lock_after_20s(self):
        c = self.client.post('/api/lucky7/place-bet/', {
            'betType': 'BELOW_7',
            'betAmount': 100,
        }, format='json').data['data']
        self.assertEqual(c['walletBalance'], 900.0)

        u1 = self.client.post(f"/api/lucky7/{c['betId']}/update-bet/", {
            'betType': 'ABOVE_7',
            'betAmount': 300,
        }, format='json')
        self.assertEqual(u1.status_code, 200)
        self.assertEqual(u1.data['data']['betType'], 'ABOVE_7')
        self.assertEqual(u1.data['data']['betAmount'], 300.0)
        self.assertEqual(u1.data['data']['walletBalance'], 700.0)

        LiveGameRound.objects.filter(round_id=c['roundId']).update(
            betting_closes_at=timezone.now() - timedelta(seconds=1)
        )
        u2 = self.client.post(f"/api/lucky7/{c['betId']}/update-bet/", {
            'betType': 'BELOW_7',
            'betAmount': 50,
        }, format='json')
        self.assertEqual(u2.status_code, 400)
