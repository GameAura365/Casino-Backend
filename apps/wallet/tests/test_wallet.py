"""
Wallet Unit and Concurrency Tests.
"""
from decimal import Decimal
from django.test import TestCase
from django.contrib.auth import get_user_model
from apps.wallet.services import WalletService
from apps.wallet.repositories import WalletRepository

User = get_user_model()


class WalletServiceTestCase(TestCase):
    """Test suite for WalletService operations."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='walletplayer',
            email='walletplayer@example.com',
            phone='9111222333',
            password='Password123!',
            role='USER',
        )

    def test_credit_and_debit_coins(self):
        wallet, tx = WalletService.credit_coins(
            user=self.user,
            amount=Decimal('500.00'),
            description='Test initial deposit',
        )
        self.assertEqual(wallet.available_coins, Decimal('500.00'))

        wallet, tx_debit = WalletService.debit_coins(
            user=self.user,
            amount=Decimal('200.00'),
            description='Test withdrawal',
        )
        self.assertEqual(wallet.available_coins, Decimal('300.00'))
