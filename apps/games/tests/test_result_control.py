"""
Tests for Unified 10-Round Bot/User Win Pattern & 15-Second Admin Result Override.
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from apps.games.services.result_control_service import GameResultControlService
from apps.games.andhra_bhar.services.andhra_bhar_service import AndhraBharService
from apps.wallets.services import WalletService

User = get_user_model()


class ResultControlTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='rc_admin',
            email='rc_admin@example.com',
            phone='9111111101',
            password='Password123!',
            role='ADMIN',
            must_change_password=False,
        )
        self.player = User.objects.create_user(
            username='rc_player',
            email='rc_player@example.com',
            phone='9111111102',
            password='Password123!',
            role='USER',
            must_change_password=False,
        )
        WalletService.credit_coins(self.player, Decimal('5000.00'), description='Seed')

    def test_10_round_bot_user_pattern_cycle(self):
        expected = ['BOT', 'USER', 'USER', 'BOT', 'BOT', 'BOT', 'USER', 'USER', 'BOT', 'BOT']
        actual = [GameResultControlService.next_pattern_outcome('DRAGON_TIGER')[0] for _ in range(10)]
        self.assertEqual(actual, expected)
        # 11th and 12th repeat from start
        self.assertEqual(GameResultControlService.next_pattern_outcome('DRAGON_TIGER')[0], 'BOT')
        self.assertEqual(GameResultControlService.next_pattern_outcome('DRAGON_TIGER')[0], 'USER')

    def test_rummy_only_2_bot_1_user_pattern_cycle(self):
        expected = ['BOT', 'BOT', 'USER', 'BOT', 'BOT', 'USER', 'BOT', 'BOT', 'USER']
        actual = [GameResultControlService.next_pattern_outcome('RUMMY')[0] for _ in range(9)]
        self.assertEqual(actual, expected)
        # Other games remain on the 10-round pattern unaffected by RUMMY
        self.assertEqual(GameResultControlService.next_pattern_outcome('LUCKY_7')[0], 'BOT')
        self.assertEqual(GameResultControlService.next_pattern_outcome('LUCKY_7')[0], 'USER')

    def test_admin_15s_override_controls_game_result(self):
        # Player creates an Andar Bahar round selecting ANDHRA
        created = AndhraBharService.create_game(
            user=self.player,
            selection='ANDHRA',
            bet_amount=Decimal('100.00'),
        )
        game_id = created['gameId']

        admin_client = APIClient()
        admin_client.force_authenticate(user=self.admin)

        # Admin sees the live round in /api/admin/live-rounds/
        live_resp = admin_client.get('/api/admin/live-rounds/')
        self.assertEqual(live_resp.status_code, 200)
        rounds = live_resp.data['data']['rounds']
        self.assertTrue(any(r['round_id'] == game_id and r['game_type'] == 'ANDHRA_BHAR' for r in rounds))

        # Admin declares BHAR as winner (even though round 1 pattern would be BOT -> BHAR, test explicit override to ANDHRA)
        decl_resp = admin_client.post('/api/admin/live-rounds/declare/', {
            'game_type': 'ANDHRA_BHAR',
            'round_id': game_id,
            'winning_side': 'ANDHRA',
        }, format='json')
        self.assertEqual(decl_resp.status_code, 200)

        # Declare game result -> uses Admin's declared ANDHRA
        result = AndhraBharService.declare_result(game_id, user=self.player)
        self.assertEqual(result['winningSide'], 'ANDHRA')
        self.assertEqual(result['status'], 'WIN')

