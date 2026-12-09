from datetime import timedelta
from decimal import Decimal
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import UserProfile
from apps.agents.models import AgentProfile
from apps.wallets.models import Wallet, WalletTransaction
from apps.agents.commission_service import AgentCommissionService

User = get_user_model()


class AgentWinCommissionTests(TestCase):
    def setUp(self):
        self.admin_user, _ = User.objects.get_or_create(
            username='comm_admin',
            defaults={
                'email': 'comm_admin@example.com',
                'phone': '9990000001',
                'role': 'ADMIN',
                'is_active': True,
            }
        )
        self.admin_wallet, _ = Wallet.objects.get_or_create(
            user=self.admin_user,
            defaults={'available_coins': Decimal('1000.00')}
        )
        self.admin_wallet.available_coins = Decimal('1000.00')
        self.admin_wallet.save()

        self.agent_user = User.objects.create_user(
            username='comm_agent',
            email='comm_agent@example.com',
            phone='9990001111',
            password='Agent@123',
            role='AGENT',
        )
        self.agent_profile, _ = AgentProfile.objects.get_or_create(
            user=self.agent_user,
            defaults={'agent_code': 'AG-COMM01'}
        )
        self.agent_profile.commission_percentage = Decimal('10.00')
        self.agent_profile.is_active = True
        self.agent_profile.save()
        self.agent_wallet, _ = Wallet.objects.get_or_create(
            user=self.agent_user,
            defaults={'available_coins': Decimal('500.00')}
        )
        self.agent_wallet.available_coins = Decimal('500.00')
        self.agent_wallet.save()

        self.player = User.objects.create_user(
            username='comm_player',
            email='comm_player@example.com',
            phone='9990002222',
            password='User@123',
            role='USER',
        )
        UserProfile.objects.update_or_create(user=self.player, defaults={'agent': self.agent_user})
        self.player_wallet, _ = Wallet.objects.get_or_create(
            user=self.player,
            defaults={'available_coins': Decimal('1000.00')}
        )
        self.player_wallet.available_coins = Decimal('1000.00')
        self.player_wallet.save()

        self.client = APIClient()
        token = str(RefreshToken.for_user(self.player).access_token)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    def test_distribute_win_with_10_percent_commission(self):
        res = AgentCommissionService.distribute_win_with_commission(
            user=self.player,
            gross_payout=Decimal('200.00'),
            reference_id='TEST-WIN-1',
            description='Test Win Payout',
        )
        self.assertEqual(res['commission_percentage'], Decimal('10.00'))
        self.assertEqual(res['commission_amount'], Decimal('20.00'))
        self.assertEqual(res['net_user_payout'], Decimal('180.00'))

        self.player_wallet.refresh_from_db()
        self.agent_wallet.refresh_from_db()
        self.admin_wallet.refresh_from_db()
        self.agent_profile.refresh_from_db()

        self.assertEqual(self.player_wallet.available_coins, Decimal('1180.00'))
        # Agent wallet & commission earned stay unchanged; Admin receives the 20.00 commission
        self.assertEqual(self.agent_wallet.available_coins, Decimal('500.00'))
        self.assertEqual(self.agent_profile.total_commission_earned, Decimal('0.00'))
        self.assertEqual(self.admin_wallet.available_coins, Decimal('1020.00'))

        admin_tx = WalletTransaction.objects.filter(user=self.admin_user, reference_id='TEST-WIN-1').first()
        self.assertIsNotNone(admin_tx)
        self.assertEqual(admin_tx.amount, Decimal('20.00'))

    def test_lucky7_win_cuts_agent_commission_and_credits_agent_wallet(self):
        resp = self.client.post('/api/lucky7/place-bet/', {
            'betType': 'EXACT_7',
            'betAmount': 100,
        }, format='json')
        self.assertEqual(resp.status_code, 201)
        bet_id = resp.data['data']['betId']
        round_id = resp.data['data']['roundId']

        # A single EXACT_7 bet is the only side with stake, so the shared round
        # auto-settles to EXACT_7 once the 25s manager window closes.
        from django.utils import timezone
        from apps.games.models import LiveGameRound
        LiveGameRound.objects.filter(round_id=round_id).update(
            declaration_deadline=timezone.now() - timedelta(seconds=1)
        )
        res_resp = self.client.get(f'/api/lucky7/{bet_id}/result/')

        self.assertEqual(res_resp.status_code, 200)
        data = res_resp.data['data']
        # Gross payout = 100 * 5 = 500. 10% commission = 50 -> User nets 450.
        self.assertEqual(data['status'], 'WIN')
        self.assertEqual(data['payout'], 450.0)

        self.player_wallet.refresh_from_db()
        self.agent_wallet.refresh_from_db()
        self.agent_profile.refresh_from_db()

        self.admin_wallet.refresh_from_db()
        # Player started with 1000 - 100 bet + 450 net win = 1350
        self.assertEqual(self.player_wallet.available_coins, Decimal('1350.00'))
        # Agent wallet stays 500; Admin receives the 50 commission (1000 + 50 = 1050)
        self.assertEqual(self.agent_wallet.available_coins, Decimal('500.00'))
        self.assertEqual(self.agent_profile.total_commission_earned, Decimal('0.00'))
        self.assertEqual(self.admin_wallet.available_coins, Decimal('1050.00'))

    def test_player_without_agent_receives_full_payout(self):
        solo_player = User.objects.create_user(
            username='solo_player',
            email='solo_player@example.com',
            phone='9990003333',
            password='User@123',
            role='USER',
        )
        solo_wallet, _ = Wallet.objects.get_or_create(
            user=solo_player,
            defaults={'available_coins': Decimal('500.00')}
        )
        solo_wallet.available_coins = Decimal('500.00')
        solo_wallet.save()

        res = AgentCommissionService.distribute_win_with_commission(
            user=solo_player,
            gross_payout=Decimal('200.00'),
            reference_id='TEST-SOLO-1',
            description='Solo Win',
        )
        self.assertEqual(res['commission_amount'], Decimal('0.00'))
        self.assertEqual(res['net_user_payout'], Decimal('200.00'))
        solo_wallet.refresh_from_db()
        self.assertEqual(solo_wallet.available_coins, Decimal('700.00'))

    def test_agent_commission_report_api_by_user_and_by_game(self):
        from rest_framework.test import APIClient

        AgentCommissionService.distribute_win_with_commission(
            user=self.player,
            gross_payout=Decimal('200.00'),
            reference_id='DT-ROUND-101',
            description='Dragon Tiger Win',
        )
        AgentCommissionService.distribute_win_with_commission(
            user=self.player,
            gross_payout=Decimal('100.00'),
            reference_id='AB-WIN-202',
            description='Andar Bahar Win',
        )

        client = APIClient()
        client.force_authenticate(user=self.admin_user)
        resp = client.get('/api/admin/commissions/')
        self.assertEqual(resp.status_code, 200)
        data = resp.data['data']
        self.assertEqual(data['summary']['total'], 30.0)
        self.assertEqual(len(data['by_user']), 1)
        self.assertEqual(data['by_user'][0]['username'], self.player.username)
        self.assertEqual(data['by_user'][0]['total_commission'], 30.0)
        self.assertEqual(data['by_user'][0]['wins_count'], 2)

        games = {g['game']: g for g in data['by_game']}
        self.assertEqual(games['Dragon Tiger']['total_commission'], 20.0)
        self.assertEqual(games['Andar Bahar']['total_commission'], 10.0)
        self.assertEqual(len(data['results']), 2)
