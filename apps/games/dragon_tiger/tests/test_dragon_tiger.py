"""
Dragon Tiger Comprehensive Test Suite.
Tests:
1. Room entry and initialization
2. Bet validation (limits, choices, wallet balance)
3. Atomic wallet deduction and bet confirmation
4. Deal and settlement with demo pattern: WIN -> LOSE -> LOSE -> WIN...
5. Payout ratio math: Dragon/Tiger (1:1) and Tie (8:1)
6. Result lookup, user bet history, and leaderboard APIs
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from apps.wallet.services.wallet_service import WalletService
from apps.games.dragon_tiger.models import DragonTigerRoom, DragonTigerRound, DragonTigerBet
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

    def test_04_deal_settlement_demo_sequence_win_lose_lose(self):
        """
        Tests the demo pattern sequence:
        Round 1: WIN  -> User wins 1:1 on Dragon (+200 credit)
        Round 2: LOSE -> User loses on Dragon (0 credit)
        Round 3: LOSE -> User loses on Dragon (0 credit)
        Round 4: WIN  -> User wins 1:1 on Dragon (+200 credit)
        """
        # Starting wallet balance: 1000
        # --- Round 1: Expect WIN ---
        r1_room = self.client.post(self.enter_room_url, {}, format='json').data['data']
        # Place & confirm 100 on DRAGON
        self.client.post(self.confirm_bet_url, {
            "room_id": r1_room['room_id'],
            "round_id": r1_room['round_id'],
            "selection": "DRAGON",
            "bet_amount": 100
        }, format='json')
        # Trigger Deal
        deal1_res = self.client.post(self.deal_url, {
            "room_id": r1_room['room_id'],
            "round_id": r1_room['round_id']
        }, format='json')
        self.assertEqual(deal1_res.status_code, status.HTTP_200_OK)
        deal1_data = deal1_res.data.get('data', deal1_res.data)
        self.assertEqual(deal1_data['sequence_outcome'], "WIN")
        self.assertEqual(deal1_data['result'], "DRAGON")
        self.assertEqual(deal1_data['total_payout'], 200.0)  # 100 + 100
        self.assertEqual(deal1_data['wallet_balance'], 1100.0)

        # --- Round 2: Expect LOSE ---
        r2_room = self.client.post(self.enter_room_url, {}, format='json').data['data']
        self.client.post(self.confirm_bet_url, {
            "room_id": r2_room['room_id'],
            "round_id": r2_room['round_id'],
            "selection": "DRAGON",
            "bet_amount": 100
        }, format='json')
        deal2_res = self.client.post(self.deal_url, {
            "room_id": r2_room['room_id'],
            "round_id": r2_room['round_id']
        }, format='json')
        deal2_data = deal2_res.data.get('data', deal2_res.data)
        self.assertEqual(deal2_data['sequence_outcome'], "LOSE")
        self.assertNotEqual(deal2_data['result'], "DRAGON")
        self.assertEqual(deal2_data['total_payout'], 0.0)
        self.assertEqual(deal2_data['wallet_balance'], 1000.0)

        # --- Round 3: Expect LOSE ---
        r3_room = self.client.post(self.enter_room_url, {}, format='json').data['data']
        self.client.post(self.confirm_bet_url, {
            "room_id": r3_room['room_id'],
            "round_id": r3_room['round_id'],
            "selection": "DRAGON",
            "bet_amount": 100
        }, format='json')
        deal3_res = self.client.post(self.deal_url, {
            "room_id": r3_room['room_id'],
            "round_id": r3_room['round_id']
        }, format='json')
        deal3_data = deal3_res.data.get('data', deal3_res.data)
        self.assertEqual(deal3_data['sequence_outcome'], "LOSE")
        self.assertNotEqual(deal3_data['result'], "DRAGON")
        self.assertEqual(deal3_data['total_payout'], 0.0)
        self.assertEqual(deal3_data['wallet_balance'], 900.0)

        # --- Round 4: Sequence repeats -> Expect WIN ---
        r4_room = self.client.post(self.enter_room_url, {}, format='json').data['data']
        self.client.post(self.confirm_bet_url, {
            "room_id": r4_room['room_id'],
            "round_id": r4_room['round_id'],
            "selection": "DRAGON",
            "bet_amount": 100
        }, format='json')
        deal4_res = self.client.post(self.deal_url, {
            "room_id": r4_room['room_id'],
            "round_id": r4_room['round_id']
        }, format='json')
        deal4_data = deal4_res.data.get('data', deal4_res.data)
        self.assertEqual(deal4_data['sequence_outcome'], "WIN")
        self.assertEqual(deal4_data['result'], "DRAGON")
        self.assertEqual(deal4_data['total_payout'], 200.0)
        self.assertEqual(deal4_data['wallet_balance'], 1000.0)

    def test_05_tie_payout_ratio_8_to_1(self):
        """
        Tests Tie payout ratio:
        Bet 100 on TIE.
        If Tie wins -> Payout is 100 + 800 = 900.
        """
        enter_res = self.client.post(self.enter_room_url, {}, format='json').data['data']
        # Ensure sequence index is at 0 (WIN)
        room = DragonTigerRoom.objects.get(id=enter_res['room_id'])
        room.sequence_index = 0
        room.save()

        # Confirm bet on TIE
        self.client.post(self.confirm_bet_url, {
            "room_id": enter_res['room_id'],
            "round_id": enter_res['round_id'],
            "selection": "TIE",
            "bet_amount": 100
        }, format='json')

        deal_res = self.client.post(self.deal_url, {
            "room_id": enter_res['room_id'],
            "round_id": enter_res['round_id']
        }, format='json')
        deal_data = deal_res.data.get('data', deal_res.data)

        self.assertEqual(deal_data['sequence_outcome'], "WIN")
        self.assertEqual(deal_data['result'], "TIE")
        self.assertEqual(deal_data['total_payout'], 900.0)  # 100 + 800 = 900
        # 1000 - 100 + 900 = 1800
        self.assertEqual(deal_data['wallet_balance'], 1800.0)

    def test_06_result_history_and_leaderboard_endpoints(self):
        """Verifies GET result, GET history, and GET leaderboard."""
        # Enter, bet, and deal
        r_room = self.client.post(self.enter_room_url, {}, format='json').data['data']
        self.client.post(self.confirm_bet_url, {
            "room_id": r_room['room_id'],
            "round_id": r_room['round_id'],
            "selection": "DRAGON",
            "bet_amount": 100
        }, format='json')
        self.client.post(self.deal_url, {
            "room_id": r_room['room_id'],
            "round_id": r_room['round_id']
        }, format='json')

        # 1. Result endpoint
        result_url = reverse('v1:dragon-tiger:result', kwargs={'round_id': r_room['round_id']})
        res = self.client.get(result_url)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        result_data = res.data.get('data', res.data)
        self.assertEqual(result_data['round_id'], r_room['round_id'])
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
        payload = {"room_id": room['room_id'], "round_id": room['round_id']}

        first = self.client.post(self.deal_url, payload, format='json')
        self.assertEqual(first.status_code, status.HTTP_200_OK)

        second = self.client.post(self.deal_url, payload, format='json')
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        data = second.data.get('data', second.data)
        self.assertEqual(data['message'], 'Round was already settled')
        self.assertEqual(data['round_id'], room['round_id'])
        self.assertIn('next_round', data)
        self.assertNotEqual(data['next_round']['round_id'], room['round_id'])

    def test_08_domain_validation_returns_400_not_500(self):
        """Domain rule violations (closed betting window) are client errors."""
        room = self.client.post(self.enter_room_url, {}, format='json').data['data']
        self.client.post(self.deal_url, {
            "room_id": room['room_id'], "round_id": room['round_id']
        }, format='json')

        res = self.client.post(self.place_bet_url, {
            "room_id": room['room_id'],
            "round_id": room['round_id'],
            "selection": "DRAGON",
            "bet_amount": 100,
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(res.data.get('success', True))
        self.assertIn('closed', res.data.get('message', ''))

    def test_09_db_quota_error_is_clean_503(self):
        """MySQL 1226 is a retryable 503, never an uncaught 500."""
        from django.db.utils import OperationalError
        from core.exceptions import custom_exception_handler
        from core.middleware.database_resilience import DatabaseResilienceMiddleware

        exc = OperationalError(
            "(1226, \"User 'user' has exceeded the 'max_connections_per_hour' "
            "resource (current value: 500)\")"
        )

        handler_response = custom_exception_handler(exc, {})
        self.assertEqual(handler_response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(handler_response.data['errors']['code'], 'DB_QUOTA_EXCEEDED')
        self.assertEqual(handler_response.headers['Retry-After'], '60')

        middleware = DatabaseResilienceMiddleware(lambda request: None)
        middleware_response = middleware.process_exception(None, exc)
        self.assertEqual(middleware_response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(middleware_response['Retry-After'], '60')
