"""
Dragon Tiger Comprehensive Test Suite.
Tests:
1. Room entry and initialization
2. Bet validation (limits, choices, wallet balance)
3. Atomic wallet deduction and bet confirmation
4. Deal and settlement with the shared 10-round Bot/User pattern:
   BOT, USER, USER, BOT, BOT, BOT, USER, USER, BOT, BOT
5. Payout ratio math: Dragon/Tiger (1:1) and Tie (8:1)
6. Result lookup, user bet history, and leaderboard APIs
"""
from decimal import Decimal
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase
from apps.wallet.services.wallet_service import WalletService
from apps.games.dragon_tiger.models import DragonTigerRoom, DragonTigerRound, DragonTigerBet
from apps.games.models import GamePatternCounter, LiveGameRound
from apps.games.dragon_tiger.constants import (
    DragonTigerSelection,
    DragonTigerRoundStatus,
    DragonTigerWinStatus,
    DEFAULT_MIN_BET,
    DEFAULT_MAX_BET,
)

User = get_user_model()


class DragonTigerTests(APITestCase):
    def setUp(self):
        import uuid
        uid = uuid.uuid4().hex[:6]
        # Create test player with unique phone and email
        self.user = User.objects.create_user(
            username=f'dt_player_{uid}',
            email=f'dt_{uid}@example.com',
            phone=f'9{uuid.uuid4().int % 1000000000:09d}',
            password='TestPassword123!',
            role='USER'
        )
        self.client.force_authenticate(user=self.user)

        # Fund user wallet with 1,000 coins
        self.wallet, _ = WalletService.credit_coins(
            user=self.user,
            amount=Decimal('1000.00'),
            description="Initial test balance"
        )

        # URL Endpoints
        self.enter_room_url = reverse('v1:dragon-tiger:enter-room')
        self.place_bet_url = reverse('v1:dragon-tiger:place-bet')
        self.confirm_bet_url = reverse('v1:dragon-tiger:confirm-bet')
        self.deal_url = reverse('v1:dragon-tiger:deal')
        self.history_url = reverse('v1:dragon-tiger:history')
        self.leaderboard_url = reverse('v1:dragon-tiger:leaderboard')

    def test_01_enter_room(self):
        """User enters room; should return active room and betting window."""
        response = self.client.post(self.enter_room_url, {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        res_data = response.data.get('data', response.data)
        self.assertIn('room_id', res_data)
        self.assertEqual(res_data['status'], DragonTigerRoundStatus.BETTING_OPEN)
        self.assertGreater(res_data['remaining_time'], 0)
        self.assertEqual(res_data['min_bet'], float(DEFAULT_MIN_BET))
        self.assertEqual(res_data['max_bet'], float(DEFAULT_MAX_BET))
        self.assertIn('round_id', res_data)

    def test_02_place_bet_validations(self):
        """Validates selection, minimum stake, maximum stake, and wallet balance."""
        enter_res = self.client.post(self.enter_room_url, {}, format='json')
        room_data = enter_res.data.get('data', enter_res.data)
        room_id = room_data['room_id']
        round_id = room_data['round_id']

        # Invalid selection
        res_invalid_sel = self.client.post(self.place_bet_url, {
            "room_id": room_id,
            "round_id": round_id,
            "selection": "INVALID_SIDE",
            "bet_amount": 100
        }, format='json')
        self.assertEqual(res_invalid_sel.status_code, status.HTTP_400_BAD_REQUEST)

        # Below minimum stake (< 10)
        res_low = self.client.post(self.place_bet_url, {
            "room_id": room_id,
            "round_id": round_id,
            "selection": "DRAGON",
            "bet_amount": 5
        }, format='json')
        self.assertEqual(res_low.status_code, status.HTTP_400_BAD_REQUEST)

        # Above maximum stake (> 50,000)
        res_high = self.client.post(self.place_bet_url, {
            "room_id": room_id,
            "round_id": round_id,
            "selection": "DRAGON",
            "bet_amount": 60000
        }, format='json')
        self.assertEqual(res_high.status_code, status.HTTP_400_BAD_REQUEST)

        # Exceeds available balance (1000)
        res_insufficient = self.client.post(self.place_bet_url, {
            "room_id": room_id,
            "round_id": round_id,
            "selection": "DRAGON",
            "bet_amount": 2000
        }, format='json')
        self.assertEqual(res_insufficient.status_code, status.HTTP_400_BAD_REQUEST)

        # Valid bet placement preview
        res_valid = self.client.post(self.place_bet_url, {
            "room_id": room_id,
            "round_id": round_id,
            "selection": "DRAGON",
            "bet_amount": 100
        }, format='json')
        self.assertEqual(res_valid.status_code, status.HTTP_200_OK)
        valid_data = res_valid.data.get('data', res_valid.data)
        self.assertEqual(valid_data['message'], "Confirm Bet")
        self.assertEqual(valid_data['selection'], "DRAGON")
        self.assertEqual(valid_data['bet_amount'], 100.0)
        self.assertEqual(valid_data['wallet_balance'], 1000.0)

    def test_03_confirm_bet_wallet_deduction(self):
        """Confirming bet must atomically deduct wallet balance and persist pending bet."""
        enter_res = self.client.post(self.enter_room_url, {}, format='json')
        room_data = enter_res.data.get('data', enter_res.data)
        room_id = room_data['room_id']
        round_id = room_data['round_id']

        confirm_res = self.client.post(self.confirm_bet_url, {
            "room_id": room_id,
            "round_id": round_id,
            "selection": "DRAGON",
            "bet_amount": 100
        }, format='json')
        self.assertEqual(confirm_res.status_code, status.HTTP_201_CREATED)
        confirm_data = confirm_res.data.get('data', confirm_res.data)
        self.assertEqual(confirm_data['status'], 'confirmed')
        self.assertEqual(confirm_data['wallet_balance'], 900.0)

        # Verify database record
        bet = DragonTigerBet.objects.get(id=confirm_data['bet_id'])
        self.assertEqual(bet.selection, 'DRAGON')
        self.assertEqual(bet.amount, Decimal('100.00'))
        self.assertEqual(bet.win_status, DragonTigerWinStatus.PENDING)

        # Verify wallet balance
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.available_coins, Decimal('900.00'))

    def _expire_shared_round(self, round_id: int):
        rd = DragonTigerRound.objects.get(id=round_id)
        if rd.live_round_id:
            LiveGameRound.objects.filter(pk=rd.live_round_id).update(
                betting_closes_at=timezone.now() - timedelta(seconds=11),
                declaration_deadline=timezone.now() - timedelta(seconds=1),
                round_ends_at=timezone.now() - timedelta(seconds=1),
            )

    def test_04_deal_settlement_least_total_stake(self):
        """
        Tests shared-round auto-settlement for Dragon Tiger:
        - Round 1: sole bet 100 on DRAGON (TIGER=0, TIE=0) -> 0-coin side TIGER wins
        - Round 2: player 1 bets 150 on DRAGON, player 2 bets 50 on TIGER, another bets 200 on TIE -> least-total = TIGER
        """
        room = self.client.post(self.enter_room_url, {}, format='json').data['data']
        c1 = self.client.post(self.confirm_bet_url, {
            "room_id": room['room_id'],
            "round_id": room['round_id'],
            "selection": "DRAGON",
            "bet_amount": 100
        }, format='json').data['data']
        self._expire_shared_round(c1['round_id'])
        deal1 = self.client.post(self.deal_url, {
            "room_id": room['room_id'],
            "round_id": c1['round_id']
        }, format='json')
        self.assertEqual(deal1.status_code, status.HTTP_200_OK)
        d1 = deal1.data.get('data', deal1.data)
        self.assertEqual(d1['result'], 'TIGER')
        self.assertEqual(d1['total_payout'], 0.0)
        self.assertEqual(d1['wallet_balance'], 900.0)

        # Round 2: opposing smaller bet from another player wins when all sides have bets
        other = User.objects.create_user(
            username='dt_other_least',
            email='dt_other_least@example.com',
            phone='9001122334',
            password='TestPassword123!',
            role='USER',
        )
        WalletService.credit_coins(user=other, amount=Decimal('1000.00'), description="Other init")

        room2 = self.client.post(self.enter_room_url, {}, format='json').data['data']
        c2 = self.client.post(self.confirm_bet_url, {
            "room_id": room2['room_id'],
            "round_id": room2['round_id'],
            "selection": "DRAGON",
            "bet_amount": 150
        }, format='json').data['data']

        self.client.force_authenticate(user=other)
        self.client.post(self.confirm_bet_url, {
            "room_id": room2['room_id'],
            "round_id": c2['round_id'],
            "selection": "TIGER",
            "bet_amount": 50
        }, format='json')
        self.client.post(self.confirm_bet_url, {
            "room_id": room2['room_id'],
            "round_id": c2['round_id'],
            "selection": "TIE",
            "bet_amount": 200
        }, format='json')

        self.client.force_authenticate(user=self.user)
        self._expire_shared_round(c2['round_id'])
        deal2 = self.client.post(self.deal_url, {
            "room_id": room2['room_id'],
            "round_id": c2['round_id']
        }, format='json')
        self.assertEqual(deal2.status_code, status.HTTP_200_OK)
        d2 = deal2.data.get('data', deal2.data)
        self.assertEqual(d2['result'], 'TIGER')
        self.assertEqual(d2['total_payout'], 0.0)
        self.assertEqual(d2['wallet_balance'], 750.0)

    def test_05_tie_payout_ratio_8_to_1(self):
        """
        Tests Tie payout ratio:
        Bet 100 on TIE while opposing player stakes 200 on DRAGON and 200 on TIGER (TIE is least-total).
        When Tie wins -> Payout is 100 + 800 = 900.
        """
        other = User.objects.create_user(
            username='dt_tie_other',
            email='dt_tie_other@example.com',
            phone='9001122339',
            password='TestPassword123!',
            role='USER',
        )
        WalletService.credit_coins(user=other, amount=Decimal('1000.00'), description="Other tie init")

        enter_res = self.client.post(self.enter_room_url, {}, format='json').data['data']
        c_res = self.client.post(self.confirm_bet_url, {
            "room_id": enter_res['room_id'],
            "round_id": enter_res['round_id'],
            "selection": "TIE",
            "bet_amount": 100
        }, format='json').data['data']

        self.client.force_authenticate(user=other)
        self.client.post(self.confirm_bet_url, {
            "room_id": enter_res['room_id'],
            "round_id": c_res['round_id'],
            "selection": "DRAGON",
            "bet_amount": 200
        }, format='json')
        self.client.post(self.confirm_bet_url, {
            "room_id": enter_res['room_id'],
            "round_id": c_res['round_id'],
            "selection": "TIGER",
            "bet_amount": 200
        }, format='json')

        self.client.force_authenticate(user=self.user)
        self._expire_shared_round(c_res['round_id'])

        deal_res = self.client.post(self.deal_url, {
            "room_id": enter_res['room_id'],
            "round_id": c_res['round_id']
        }, format='json')
        self.assertEqual(deal_res.status_code, status.HTTP_200_OK)
        deal_data = deal_res.data.get('data', deal_res.data)

        self.assertEqual(deal_data['result'], "TIE")
        self.assertEqual(deal_data['total_payout'], 900.0)  # 100 + 800 = 900
        # 1000 - 100 + 900 = 1800
        self.assertEqual(deal_data['wallet_balance'], 1800.0)

    def test_06_result_history_and_leaderboard_endpoints(self):
        """Verifies GET result, GET history, and GET leaderboard."""
        r_room = self.client.post(self.enter_room_url, {}, format='json').data['data']
        c_res = self.client.post(self.confirm_bet_url, {
            "room_id": r_room['room_id'],
            "round_id": r_room['round_id'],
            "selection": "DRAGON",
            "bet_amount": 100
        }, format='json').data['data']
        self._expire_shared_round(c_res['round_id'])
        self.client.post(self.deal_url, {
            "room_id": r_room['room_id'],
            "round_id": c_res['round_id']
        }, format='json')

        # 1. Result endpoint
        result_url = reverse('v1:dragon-tiger:result', kwargs={'round_id': c_res['round_id']})
        res = self.client.get(result_url)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        result_data = res.data.get('data', res.data)
        self.assertEqual(result_data['round_id'], c_res['round_id'])
        self.assertIn('result', result_data)
        self.assertIn('dragon_card', result_data)
        self.assertIn('tiger_card', result_data)

        # 2. History endpoint
        history_res = self.client.get(self.history_url)
        self.assertEqual(history_res.status_code, status.HTTP_200_OK)
        history_data = history_res.data.get('data', history_res.data)
        self.assertGreater(history_data['count'], 0)

        # 3. Leaderboard endpoint
        leaderboard_res = self.client.get(self.leaderboard_url)
        self.assertEqual(leaderboard_res.status_code, status.HTTP_200_OK)
        leaderboard_data = leaderboard_res.data.get('data', leaderboard_res.data)
        self.assertIn('leaderboard', leaderboard_data)

    def test_07_duplicate_deal_is_idempotent(self):
        """A repeated deal for an already settled round must not 500."""
        room = self.client.post(self.enter_room_url, {}, format='json').data['data']
        c_res = self.client.post(self.confirm_bet_url, {
            "room_id": room['room_id'],
            "round_id": room['round_id'],
            "selection": "DRAGON",
            "bet_amount": 100
        }, format='json').data['data']
        self._expire_shared_round(c_res['round_id'])
        payload = {"room_id": room['room_id'], "round_id": c_res['round_id']}

        first = self.client.post(self.deal_url, payload, format='json')
        self.assertEqual(first.status_code, status.HTTP_200_OK)

        second = self.client.post(self.deal_url, payload, format='json')
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        data = second.data.get('data', second.data)
        self.assertEqual(data['message'], 'Round was already settled')
        self.assertEqual(data['round_id'], c_res['round_id'])
        self.assertIn('next_round', data)
        self.assertNotEqual(data['next_round']['round_id'], c_res['round_id'])

    def test_08_domain_validation_returns_400_not_500(self):
        """Domain rule violations (closed betting window) are client errors."""
        room = self.client.post(self.enter_room_url, {}, format='json').data['data']
        c_res = self.client.post(self.confirm_bet_url, {
            "room_id": room['room_id'],
            "round_id": room['round_id'],
            "selection": "DRAGON",
            "bet_amount": 100
        }, format='json').data['data']
        self._expire_shared_round(c_res['round_id'])
        self.client.post(self.deal_url, {
            "room_id": room['room_id'], "round_id": c_res['round_id']
        }, format='json')

        res = self.client.post(self.place_bet_url, {
            "room_id": room['room_id'],
            "round_id": c_res['round_id'],
            "selection": "DRAGON",
            "bet_amount": 100,
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(res.data.get('success', True))
        self.assertIn('closed', res.data.get('message', ''))

    def test_09_local_mysql_only(self):
        """Use the dedicated local MySQL instance, never the shared doctor DB."""
        from django.conf import settings

        db = settings.DATABASES['default']
        self.assertEqual(db['ENGINE'], 'django.db.backends.mysql')
        # Tests must hit a local MySQL instance, never the shared remote DB.
        self.assertIn(db['HOST'], ('127.0.0.1', 'localhost'))
        self.assertEqual(str(db['PORT']), '3307')
        self.assertNotIn('doctor', db['NAME'].lower())
        self.assertIn(db['NAME'], ('gaming_db', 'test_gaming_db'))
