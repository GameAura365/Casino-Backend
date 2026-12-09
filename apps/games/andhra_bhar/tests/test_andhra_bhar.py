"""
Unit and Integration Tests for Andhra Bhar Casino Module.
"""
from datetime import timedelta
from decimal import Decimal
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from core.exceptions.base import (
    ValidationException,
    InsufficientBalanceException,
    EntityNotFoundException,
)
from apps.wallet.services import WalletService
from apps.games.models import LiveGameRound
from apps.games.andhra_bhar.models import AndhraBharGameRound
from apps.games.andhra_bhar.constants import AndhraBharSelection, GameRoundStatus
from apps.games.andhra_bhar.services.andhra_bhar_service import AndhraBharService
from apps.games.andhra_bhar.repositories.andhra_bhar_repository import AndhraBharRepository

User = get_user_model()


class AndhraBharFlowTests(TestCase):
    """Verifies complete business logic for Andhra Bhar gameplay."""

    def setUp(self):
        import uuid
        uid = uuid.uuid4().hex[:6]
        self.user = User.objects.create_user(
            username=f'andhra_{uid}',
            email=f'andhra_{uid}@example.com',
            phone=f'9{uuid.uuid4().int % 1000000000:09d}',
            password='Password@123',
            role='USER'
        )
        self.wallet = WalletService.get_or_create_wallet(self.user)
        self.wallet.available_coins = Decimal('5000.00')
        self.wallet.save(update_fields=['available_coins'])

    def test_create_game_success(self):
        """Verifies creating game deducts bet atomically and starts countdown."""
        result = AndhraBharService.create_game(
            user=self.user,
            selection='ANDHRA',
            bet_amount=Decimal('100.00'),
            countdown=10
        )
        self.assertIn('gameId', result)
        self.assertIn('roundId', result)
        self.assertEqual(result['status'], 'STARTED')
        # The shared round owns the timing: 35s total cycle (20s betting + 15s declaration).
        self.assertEqual(result['countdown'], 35)
        self.assertTrue(result['bettingOpen'])
        self.assertEqual(result['selection'], 'ANDHRA')
        self.assertEqual(result['betAmount'], 100.0)

        # Verify wallet deduction
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.available_coins, Decimal('4900.00'))

        # Verify database record
        round_obj = AndhraBharRepository.get_by_game_id(result['gameId'])
        self.assertIsNotNone(round_obj)
        self.assertEqual(round_obj.selected_side, 'ANDHRA')
        self.assertEqual(round_obj.bet_amount, Decimal('100.00'))

    def test_create_game_zero_bet_raises_validation_exception(self):
        """Verifies bet amount of 0 is rejected with clean validation message."""
        with self.assertRaises(ValidationException) as ctx:
            AndhraBharService.create_game(
                user=self.user,
                selection='ANDHRA',
                bet_amount=Decimal('0.00'),
                countdown=10
            )
        self.assertIn("Please set a bet amount before starting the game", str(ctx.exception))

    def test_create_game_insufficient_balance(self):
        """Verifies error raised when bet exceeds balance."""
        with self.assertRaises(InsufficientBalanceException):
            AndhraBharService.create_game(
                user=self.user,
                selection='BHAR',
                bet_amount=Decimal('10000.00')
            )

    def test_create_game_invalid_selection(self):
        """Verifies selection outside ANDHRA/BHAR is rejected."""
        with self.assertRaises(ValidationException):
            AndhraBharService.create_game(
                user=self.user,
                selection='TIGER',
                bet_amount=Decimal('50.00')
            )

    def test_get_game_status(self):
        """Verifies live status and remaining countdown."""
        game = AndhraBharService.create_game(
            user=self.user,
            selection='BHAR',
            bet_amount=Decimal('50.00'),
            countdown=8
        )
        status_info = AndhraBharService.get_game_status(game['gameId'], user=self.user)
        self.assertEqual(status_info['gameId'], game['gameId'])
        self.assertIn(status_info['status'], ['RUNNING', 'STARTED'])
        self.assertGreaterEqual(status_info['remainingTime'], 0)

    def _expire_declaration_window(self, round_id: str):
        """Move a shared round past its 25s manager deadline."""
        LiveGameRound.objects.filter(round_id=round_id).update(
            declaration_deadline=timezone.now() - timedelta(seconds=1)
        )

    def test_declare_result_settles_and_credits_wallet_on_win(self):
        """Verifies result declaration, win/loss evaluation, and wallet updates."""
        game = AndhraBharService.create_game(
            user=self.user,
            selection='ANDHRA',
            bet_amount=Decimal('100.00')
        )
        # Starting balance after 100 bet: 4900
        self._expire_declaration_window(game['roundId'])
        res = AndhraBharService.declare_result(game['gameId'], user=self.user)
        self.assertIn(res['result'], ['ANDHRA', 'BHAR'])
        self.assertIn(res['status'], ['WIN', 'LOSS'])

        self.wallet.refresh_from_db()
        if res['status'] == 'WIN':
            # 1:1 win payout -> 100 * 2 = 200 credited -> new balance = 5100
            self.assertEqual(res['winAmount'], 200.0)
            self.assertEqual(self.wallet.available_coins, Decimal('5100.00'))
        else:
            self.assertEqual(res['winAmount'], 0.0)
            self.assertEqual(self.wallet.available_coins, Decimal('4900.00'))

    def test_declare_result_idempotent(self):
        """Verifies duplicate result calls return same outcome without double-crediting."""
        game = AndhraBharService.create_game(
            user=self.user,
            selection='ANDHRA',
            bet_amount=Decimal('100.00')
        )
        self._expire_declaration_window(game['roundId'])
        res1 = AndhraBharService.declare_result(game['gameId'], user=self.user)
        self.wallet.refresh_from_db()
        balance_after_res1 = self.wallet.available_coins

        # Second call
        res2 = AndhraBharService.declare_result(game['gameId'], user=self.user)
        self.wallet.refresh_from_db()

        self.assertEqual(res1['result'], res2['result'])
        self.assertEqual(res1['winAmount'], res2['winAmount'])
        self.assertEqual(self.wallet.available_coins, balance_after_res1)

    def test_create_game_api_accepts_20s_and_35s_countdown(self):
        """Regression test: API must accept frontend countdown=20 (and up to 60s) without max_value=10 error."""
        client = APIClient()
        client.force_authenticate(user=self.user)
        url = reverse('andhra_bhar:create')

        for countdown_val in (20, 35):
            response = client.post(
                url,
                {'selection': 'ANDHRA', 'betAmount': 50, 'countdown': countdown_val},
                format='json',
            )
            self.assertEqual(response.status_code, 201, msg=response.content)
            payload = response.json()
            self.assertEqual(payload['data'].get('selection'), 'ANDHRA')
            self.assertEqual(payload.get('countdown'), 35)

    def test_sole_bhar_bet_loses_to_zero_coin_andhra(self):
        """When BHAR=50 and ANDHRA=0, ANDHRA has the least coins and must win."""
        game = AndhraBharService.create_game(
            user=self.user,
            selection='BHAR',
            bet_amount=Decimal('50.00'),
        )
        self._expire_declaration_window(game['roundId'])
        res = AndhraBharService.declare_result(game['gameId'], user=self.user)
        self.assertEqual(res['result'], 'ANDHRA')
        self.assertEqual(res['status'], 'LOSS')
        self.assertEqual(res['winAmount'], 0.0)
