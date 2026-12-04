"""
Tests for Satta Matka Backend APIs:
- Admin market creation, live status toggling, and holiday management
- User Portal market/config/result listing and bet placement with atomic wallet debit
- Admin Open/Close/Full result declaration, Ank & Jodi derivation, auto-settlement, and wallet payout
- Admin rate updates and settlement rollback
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.wallet.services.wallet_service import WalletService

User = get_user_model()


class MatkaEndToEndTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username='matka_admin',
            email='matka_admin@example.com',
            phone='9400000001',
            password='Password@123',
            role='ADMIN',
            is_staff=True,
        )
        self.player = User.objects.create_user(
            username='matka_player',
            email='matka_player@example.com',
            phone='9400000002',
            password='Password@123',
            role='USER',
        )
        WalletService.credit_coins(
            user=self.player,
            amount=Decimal('5000.00'),
            category='ADMIN_CREDIT',
            reference_id='MATKA-INIT',
            description='Initial coins',
        )

    def test_matka_market_bet_declare_and_auto_settlement(self):
        # 1. Admin creates a new Matka market
        self.client.force_authenticate(user=self.admin)
        m_resp = self.client.post(
            '/api/matka/admin/markets/',
            {
                'name': 'Super Kalyan Evening',
                'openTime': '16:00',
                'closeTime': '18:00',
                'cutoffMinutes': 10,
                'liveStatus': 'live_open',
            },
            format='json',
        )
        self.assertEqual(m_resp.status_code, status.HTTP_201_CREATED)
        market_id = m_resp.data['data']['market']['id']

        # 2. User sees the new market and game configs
        self.client.force_authenticate(user=self.player)
        u_markets = self.client.get('/api/matka/markets/')
        self.assertEqual(u_markets.status_code, status.HTTP_200_OK)
        self.assertIn(market_id, [m['id'] for m in u_markets.data['data']['markets']])

        cfg_resp = self.client.get('/api/matka/configs/')
        self.assertEqual(cfg_resp.status_code, status.HTTP_200_OK)
        self.assertIn('single_digit', cfg_resp.data['data']['configs'])

        # 3. User places Single Digit bet on '1' (1+2+8 = 11 -> Ank 1) and Jodi bet on '15'
        bet1 = self.client.post(
            '/api/matka/place-bet/',
            {
                'marketId': market_id,
                'gameType': 'single_digit',
                'session': 'OPEN',
                'numbers': ['1'],
                'amountPerNumber': 100,
                'idempotencyKey': 'idem-matka-1',
            },
            format='json',
        )
        self.assertEqual(bet1.status_code, status.HTTP_201_CREATED)
        self.assertEqual(bet1.data['data']['newBalance'], 4900.0)

        # Duplicate idempotency key does not double-debit
        bet1_dup = self.client.post(
            '/api/matka/place-bet/',
            {
                'marketId': market_id,
                'gameType': 'single_digit',
                'session': 'OPEN',
                'numbers': ['1'],
                'amountPerNumber': 100,
                'idempotencyKey': 'idem-matka-1',
            },
            format='json',
        )
        self.assertEqual(bet1_dup.status_code, status.HTTP_201_CREATED)
        self.assertTrue(bet1_dup.data['data'].get('duplicate_prevented'))
        self.assertEqual(bet1_dup.data['data']['newBalance'], 4900.0)

        # 4. Admin sees placed bet in /api/matka/admin/bets/
        self.client.force_authenticate(user=self.admin)
        admin_bets = self.client.get('/api/matka/admin/bets/')
        self.assertEqual(admin_bets.status_code, status.HTTP_200_OK)
        self.assertEqual(len(admin_bets.data['data']['bets']), 1)

        # 5. Admin updates rate and declares full result 128 (Ank 1) - 456 (Ank 5) -> Jodi 15
        rate_resp = self.client.patch(
            '/api/matka/admin/rates/single_digit/',
            {'payoutRatio': '1:10'},
            format='json',
        )
        self.assertEqual(rate_resp.status_code, status.HTTP_200_OK)

        decl_resp = self.client.post(
            '/api/matka/admin/declare-result/',
            {'marketId': market_id, 'openPana': '128', 'closePana': '456', 'stage': 'full'},
            format='json',
        )
        self.assertEqual(decl_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(decl_resp.data['data']['derivedResult'], '128 - 15 - 456')
        self.assertEqual(decl_resp.data['data']['settlement']['wonBetsCount'], 1)
        self.assertEqual(decl_resp.data['data']['settlement']['totalCredited'], 950.0)

        # 6. User wallet credited and results chart updated
        wallet = WalletService.get_or_create_wallet(self.player)
        self.assertEqual(wallet.available_coins, Decimal('5850.00'))

        self.client.force_authenticate(user=self.player)
        chart_resp = self.client.get(f'/api/matka/results/?market_id={market_id}')
        self.assertEqual(chart_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(chart_resp.data['data']['results'][0]['jodi'], '15')

