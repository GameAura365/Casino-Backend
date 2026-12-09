from datetime import timedelta
from decimal import Decimal
from django.test import TestCase
from django.utils import timezone
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.wallets.models import Wallet
from apps.games.models import LiveGameRound
from apps.games.lucky_7.constants import Lucky7BetType, Lucky7WinStatus
from apps.games.lucky_7.models import Lucky7Bet
from apps.games.lucky_7.services.lucky_7_service import Lucky7Service

User = get_user_model()


class Lucky7GameTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='lucky7_player',
            email='lucky7_player@example.com',
            phone='9998887771',
            password='User@123',
            role='USER',
        )
        self.wallet, _ = Wallet.objects.get_or_create(
            user=self.user,
            defaults={'available_coins': Decimal('1000.00')}
        )
        self.wallet.available_coins = Decimal('1000.00')
        self.wallet.save()

        self.client = APIClient()
        token = str(RefreshToken.for_user(self.user).access_token)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    def _expire_round(self, bet_id: str):
        bet = Lucky7Bet.objects.get(bet_id=bet_id)
        LiveGameRound.objects.filter(pk=bet.live_round_id).update(
            declaration_deadline=timezone.now() - timedelta(seconds=1)
        )

    def test_place_bet_and_win_exact_7_5x(self):
        resp = self.client.post('/api/lucky7/place-bet/', {
            'betType': 'EXACT_7',
            'betAmount': 100,
        }, format='json')
        self.assertEqual(resp.status_code, 201)
        bet_id = resp.data['data']['betId']
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.available_coins, Decimal('900.00'))

        # Opposing player stakes more on BELOW_7 and ABOVE_7 so EXACT_7 (100) is
        # the least-total side across all 3 sides: dice (3, 4) -> total 7 -> 5x payout = 500.
        other = User.objects.create_user(
            username='lucky7_exact_other',
            email='lucky7_exact_other@example.com',
            phone='9998887773',
            password='User@123',
            role='USER',
        )
        other_wallet, _ = Wallet.objects.get_or_create(user=other)
        other_wallet.available_coins = Decimal('1000.00')
        other_wallet.save(update_fields=['available_coins'])
        Lucky7Service.place_bet(other, Lucky7BetType.BELOW_7, Decimal('200.00'))
        Lucky7Service.place_bet(other, Lucky7BetType.ABOVE_7, Decimal('200.00'))

        self._expire_round(bet_id)
        res_resp = self.client.get(f'/api/lucky7/{bet_id}/result/')
        self.assertEqual(res_resp.status_code, 200)
        res_data = res_resp.data['data']
        self.assertEqual(res_data['status'], Lucky7WinStatus.WIN)
        self.assertEqual(res_data['dice1'], 3)
        self.assertEqual(res_data['dice2'], 4)
        self.assertEqual(res_data['total'], 7)
        self.assertEqual(res_data['payout'], 500.0)

        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.available_coins, Decimal('1400.00'))

    def test_place_bet_below_7_loss(self):
        resp = self.client.post('/api/lucky7/place-bet/', {
            'betType': 'BELOW_7',
            'betAmount': 200,
        }, format='json')
        self.assertEqual(resp.status_code, 201)
        bet_id = resp.data['data']['betId']

        # A second player stakes less on ABOVE_7, making ABOVE_7 the least-total
        # side. BELOW_7 therefore loses the automatic settlement.
        other = User.objects.create_user(
            username='lucky7_other',
            email='lucky7_other@example.com',
            phone='9998887772',
            password='User@123',
            role='USER',
        )
        other_wallet, _ = Wallet.objects.get_or_create(user=other)
        other_wallet.available_coins = Decimal('1000.00')
        other_wallet.save(update_fields=['available_coins'])
        Lucky7Service.place_bet(other, Lucky7BetType.ABOVE_7, Decimal('50.00'))

        self._expire_round(bet_id)
        res_resp = self.client.get(f'/api/lucky7/{bet_id}/result/')
        self.assertEqual(res_resp.status_code, 200)
        self.assertEqual(res_resp.data['data']['status'], Lucky7WinStatus.LOSS)
        self.assertEqual(res_resp.data['data']['payout'], 0.0)
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.available_coins, Decimal('800.00'))

    def test_prevent_duplicate_pending_bet(self):
        resp1 = self.client.post('/api/lucky7/place-bet/', {
            'betType': 'ABOVE_7',
            'betAmount': 100,
        }, format='json')
        self.assertEqual(resp1.status_code, 201)

        # A second pending bet on the same spot in the same round is rejected.
        resp2 = self.client.post('/api/lucky7/place-bet/', {
            'betType': 'ABOVE_7',
            'betAmount': 100,
        }, format='json')
        self.assertEqual(resp2.status_code, 400)

    def test_insufficient_balance_rejected(self):
        resp = self.client.post('/api/lucky7/place-bet/', {
            'betType': 'BELOW_7',
            'betAmount': 5000,
        }, format='json')
        self.assertEqual(resp.status_code, 400)

    def test_history_endpoint(self):
        Lucky7Bet.objects.create(
            bet_id='L7-HIST01',
            user=self.user,
            bet_type=Lucky7BetType.ABOVE_7,
            bet_amount=Decimal('50.00'),
            dice_1=5,
            dice_2=6,
            total=11,
            result=Lucky7BetType.ABOVE_7,
            win_status=Lucky7WinStatus.WIN,
            payout=Decimal('100.00'),
        )
        resp = self.client.get('/api/lucky7/history/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data['data']), 1)
        self.assertEqual(resp.data['data'][0]['betId'], 'L7-HIST01')

