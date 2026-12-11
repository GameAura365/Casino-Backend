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

    def test_featured_market_today_result_redaction_and_7_day_history(self):
        from datetime import datetime
        from apps.games.matka.services import IST_TZ, MatkaService, ensure_default_seed

        ensure_default_seed()

        # Public featured endpoint returns today's featured market + history
        feat_resp = self.client.get('/api/matka/featured/?days=7')
        self.assertEqual(feat_resp.status_code, status.HTTP_200_OK)
        feat_data = feat_resp.data['data']
        market_id = feat_data['market']['id']
        self.assertIn('name', feat_data['market'])
        self.assertIn('openTime', feat_data['market'])
        self.assertIn('closeTime', feat_data['market'])
        self.assertGreaterEqual(len(feat_data['history']), 6)

        # History is ordered newest first
        dates = [row['date'] for row in feat_data['history']]
        self.assertEqual(dates, sorted(dates, reverse=True))

        # Today-result and history endpoints succeed cleanly for featured market
        today_resp = self.client.get(f'/api/matka/markets/{market_id}/today-result/')
        self.assertEqual(today_resp.status_code, status.HTTP_200_OK)
        self.assertIn('date', today_resp.data['data']['result'])

        hist_resp = self.client.get(f'/api/matka/markets/{market_id}/history/?days=7')
        self.assertEqual(hist_resp.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(hist_resp.data['data']['history']), 6)

        # Admin declares open_only on sridevi-friday then tests BEFORE_OPEN / OPEN_REVEALED / CLOSED redaction
        self.client.force_authenticate(user=self.admin)
        open_decl = self.client.post(
            '/api/matka/admin/declare-result/',
            {'marketId': 'sridevi-friday', 'openPana': '258', 'stage': 'open_only', 'date': '2026-12-04'},
            format='json',
        )
        self.assertEqual(open_decl.status_code, status.HTTP_200_OK)
        self.assertEqual(open_decl.data['data']['derivedResult'], '258 - 5* - ***')

        before_open_dt = datetime(2026, 12, 4, 10, 0, tzinfo=IST_TZ)
        open_revealed_dt = datetime(2026, 12, 4, 17, 15, tzinfo=IST_TZ)
        closed_dt = datetime(2026, 12, 4, 19, 0, tzinfo=IST_TZ)

        before_res = MatkaService.get_today_result_for_user('sridevi-friday', now_override=before_open_dt)
        self.assertEqual(before_res, {'date': '2026-12-04'})

        live_res = MatkaService.get_today_result_for_user('sridevi-friday', now_override=open_revealed_dt)
        self.assertEqual(live_res, {'date': '2026-12-04', 'openPanna': '258'})

        # Admin declares close_only -> upserts same date row cleanly with openPanna 258 + jodi 55 + closePanna 456
        close_decl = self.client.post(
            '/api/matka/admin/declare-result/',
            {'marketId': 'sridevi-friday', 'closePana': '456', 'stage': 'close_only', 'date': '2026-12-04'},
            format='json',
        )
        self.assertEqual(close_decl.status_code, status.HTTP_200_OK)
        self.assertEqual(close_decl.data['data']['derivedResult'], '258 - 55 - 456')

        closed_res = MatkaService.get_today_result_for_user('sridevi-friday', now_override=closed_dt)
        self.assertEqual(
            closed_res,
            {'date': '2026-12-04', 'openPanna': '258', 'jodi': '55', 'closePanna': '456'},
        )


class DeluxeMatkaEndToEndTests(TestCase):
    """Verifies Deluxe Matka across User, Admin, and Casino Manager portals."""

    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username='deluxe_admin',
            email='deluxe_admin@example.com',
            phone='9410000001',
            password='Password@123',
            role='ADMIN',
            is_staff=True,
        )
        self.manager = User.objects.create_user(
            username='deluxe_manager',
            email='deluxe_manager@example.com',
            phone='9410000002',
            password='Password@123',
            role='MANAGER',
        )
        self.player = User.objects.create_user(
            username='deluxe_player',
            email='deluxe_player@example.com',
            phone='9410000003',
            password='Password@123',
            role='USER',
        )
        WalletService.credit_coins(
            user=self.player,
            amount=Decimal('10000.00'),
            category='ADMIN_CREDIT',
            reference_id='DELUXE-INIT',
            description='Initial coins',
        )

    def test_role_permissions_and_settings_sync(self):
        # Player cannot access manage, declare, or history endpoints
        self.client.force_authenticate(user=self.player)
        self.assertEqual(self.client.get('/api/matka/deluxe/manage/').status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get('/api/matka/deluxe/history/').status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.post('/api/matka/deluxe/declare/', {'stage': 'OPEN', 'panna': '369'}, format='json').status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Admin updates cut-offs and multipliers
        self.client.force_authenticate(user=self.admin)
        upd = self.client.patch(
            '/api/matka/deluxe/manage/',
            {
                'openCutoff': '23:58',
                'closeCutoff': '23:59',
                'minStake': 20,
                'maxStake': 20000,
                'rates': [{'id': 'SINGLE_ANK', 'multiplier': 10}],
            },
            format='json',
        )
        self.assertEqual(upd.status_code, status.HTTP_200_OK)
        self.assertEqual(upd.data['data']['config']['openCutoff'], '23:58')
        self.assertEqual(upd.data['data']['config']['minStake'], 20.0)

        # Manager sees the exact same updated settings
        self.client.force_authenticate(user=self.manager)
        mgr_state = self.client.get('/api/matka/deluxe/manage/')
        self.assertEqual(mgr_state.status_code, status.HTTP_200_OK)
        self.assertEqual(mgr_state.data['data']['config']['openCutoff'], '23:58')
        ank_rate = next(r for r in mgr_state.data['data']['rates'] if r['id'] == 'SINGLE_ANK')
        self.assertEqual(ank_rate['multiplier'], 10.0)

        # User public endpoint also reflects live updates
        self.client.force_authenticate(user=self.player)
        pub = self.client.get('/api/matka/deluxe/')
        self.assertEqual(pub.status_code, status.HTTP_200_OK)
        self.assertEqual(pub.data['data']['market']['maxStake'], 20000.0)

    def test_batch_bet_slip_holiday_block_and_two_step_declaration(self):
        from datetime import datetime
        from unittest.mock import patch
        from apps.games.matka.services import IST_TZ

        fixed_open_now = datetime(2026, 12, 9, 12, 0, tzinfo=IST_TZ)

        # Manager configures cut-offs and custom rates
        self.client.force_authenticate(user=self.manager)
        self.client.patch(
            '/api/matka/deluxe/manage/',
            {
                'openCutoff': '14:00',
                'closeCutoff': '19:00',
                'minStake': 10,
                'maxStake': 50000,
                'rates': [{'id': 'SINGLE_ANK', 'multiplier': 9}, {'id': 'JODI', 'multiplier': 90}],
            },
            format='json',
        )

        # Mark holiday blocks bets; clearing holiday re-opens betting
        self.client.patch('/api/matka/deluxe/manage/', {'isHoliday': True}, format='json')
        self.client.force_authenticate(user=self.player)
        with patch('apps.games.matka.deluxe_service._ist_now', return_value=fixed_open_now):
            hol_bet = self.client.post(
                '/api/matka/deluxe/place-bet/',
                {'bets': [{'gameType': 'SINGLE_ANK', 'session': 'OPEN', 'number': '8', 'stake': 100}]},
                format='json',
            )
            self.assertEqual(hol_bet.status_code, status.HTTP_400_BAD_REQUEST)

        self.client.force_authenticate(user=self.manager)
        self.client.patch('/api/matka/deluxe/manage/', {'isHoliday': False}, format='json')

        # Player places 3 bets in one slip: Open Single Ank '8' (3+6+9=18 -> 8), Jodi '86', Full Sangam '369-790'
        self.client.force_authenticate(user=self.player)
        with patch('apps.games.matka.deluxe_service._ist_now', return_value=fixed_open_now):
            place = self.client.post(
                '/api/matka/deluxe/place-bet/',
                {
                    'idempotencyKey': 'dmx-slip-1',
                    'bets': [
                        {'gameType': 'SINGLE_ANK', 'session': 'OPEN', 'number': '8', 'stake': 100},
                        {'gameType': 'JODI', 'session': 'FULL', 'number': '86', 'stake': 50},
                        {'gameType': 'FULL_SANGAM', 'session': 'FULL', 'number': '369-790', 'stake': 10},
                    ],
                },
                format='json',
            )
        self.assertEqual(place.status_code, status.HTTP_201_CREATED)
        self.assertEqual(place.data['data']['newBalance'], 9840.0)
        self.assertEqual(len(place.data['data']['placedBets']), 3)

        # Admin & Manager see all 3 bets in history
        self.client.force_authenticate(user=self.admin)
        hist = self.client.get('/api/matka/deluxe/history/')
        self.assertEqual(hist.status_code, status.HTTP_200_OK)
        self.assertEqual(hist.data['data']['count'], 3)

        # Close declaration before Open fails cleanly
        bad_close = self.client.post(
            '/api/matka/deluxe/declare/',
            {'stage': 'CLOSE', 'panna': '790', 'date': '2026-12-09'},
            format='json',
        )
        self.assertEqual(bad_close.status_code, status.HTTP_400_BAD_REQUEST)

        # Step 1: Manager declares Open Panna 369 -> Ank 8 wins (100 * 9 = 900); Jodi & Full Sangam remain PENDING
        self.client.force_authenticate(user=self.manager)
        open_decl = self.client.post(
            '/api/matka/deluxe/declare/',
            {'stage': 'OPEN', 'panna': '369', 'date': '2026-12-09'},
            format='json',
        )
        self.assertEqual(open_decl.status_code, status.HTTP_200_OK)
        self.assertEqual(open_decl.data['data']['settlementSummary']['wonBetsCount'], 1)
        self.assertEqual(open_decl.data['data']['settlementSummary']['totalCredited'], 900.0)

        # Step 2: Admin declares Close Panna 790 (7+9+0=16 -> Ank 6, Jodi 86) -> settles Jodi & Full Sangam
        self.client.force_authenticate(user=self.admin)
        close_decl = self.client.post(
            '/api/matka/deluxe/declare/',
            {'stage': 'CLOSE', 'panna': '790', 'date': '2026-12-09'},
            format='json',
        )
        self.assertEqual(close_decl.status_code, status.HTTP_200_OK)
        self.assertEqual(close_decl.data['data']['formattedResult'], '369_86_790')
        self.assertEqual(close_decl.data['data']['settlementSummary']['wonBetsCount'], 2)

        # Final user bets show WON payouts across all 3 bets
        self.client.force_authenticate(user=self.player)
        my_bets = self.client.get('/api/matka/deluxe/bets/')
        self.assertEqual(my_bets.status_code, status.HTTP_200_OK)
        statuses = [b['status'] for b in my_bets.data['data']['bets']]
        self.assertEqual(statuses, ['WON', 'WON', 'WON'])

        # Removed bet types (Single Panna, Double Panna, Half Sangam) are excluded from rates & rejected on bet placement
        state_resp = self.client.get('/api/matka/deluxe/')
        rate_ids = [r['id'] for r in state_resp.data['data']['rates']]
        self.assertEqual(rate_ids, ['SINGLE_ANK', 'JODI', 'TRIPLE_PANNA', 'FULL_SANGAM'])

        with patch('apps.games.matka.deluxe_service._ist_now', return_value=fixed_open_now):
            for removed_id, sample_num in (
                ('SINGLE_PANNA', '128'),
                ('DOUBLE_PANNA', '244'),
                ('HALF_SANGAM', '8-790'),
            ):
                rej = self.client.post(
                    '/api/matka/deluxe/place-bet/',
                    {'bets': [{'gameType': removed_id, 'session': 'OPEN', 'number': sample_num, 'stake': 10}]},
                    format='json',
                )
                self.assertEqual(rej.status_code, status.HTTP_400_BAD_REQUEST)


