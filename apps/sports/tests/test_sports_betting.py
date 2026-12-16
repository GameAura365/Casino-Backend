"""Tests for Sports Bet Placement, Wallet Coin Accounting, and Vendor Result Settlement."""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.sports.models import SportsBet
from apps.wallets.models import WalletTransaction
from apps.wallets.services import WalletService

User = get_user_model()


class SportsBettingAndSettlementTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.player = User.objects.create_user(
            username='sports_bettor',
            email='sports_bettor@example.com',
            phone='9522222222',
            password='Password@123',
            role='USER',
        )
        self.admin = User.objects.create_user(
            username='sports_admin',
            email='sports_admin@example.com',
            phone='9533333333',
            password='Password@123',
            role='ADMIN',
        )
        WalletService.credit_coins(
            self.player,
            Decimal('1000.00'),
            category=WalletTransaction.Category.DEPOSIT,
            description='Initial sports bankroll',
        )

    def test_requires_auth_and_validates_insufficient_balance(self):
        unauth = self.client.post('/api/sports/bets/place/', {}, format='json')
        self.assertEqual(unauth.status_code, status.HTTP_401_UNAUTHORIZED)

        self.client.force_authenticate(user=self.player)
        too_high = self.client.post(
            '/api/sports/bets/place/',
            {
                'sport': 'cricket',
                'eventId': '36371989',
                'eventName': 'Sydney Thunder v Adelaide Strikers',
                'marketId': '1.266369402',
                'marketName': 'Match Odds',
                'selectionId': '7591770',
                'runnerName': 'Sydney Thunder',
                'betSide': 'BACK',
                'odds': 2.00,
                'stake': 5000,
            },
            format='json',
        )
        self.assertEqual(too_high.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(too_high.data['errors']['code'], 'INSUFFICIENT_BALANCE')
        self.assertEqual(
            WalletService.get_or_create_wallet(self.player).available_coins,
            Decimal('1000.00'),
        )

    def test_place_back_bet_win_adds_coins_and_is_idempotent(self):
        self.client.force_authenticate(user=self.player)
        place = self.client.post(
            '/api/sports/bets/place/',
            {
                'bets': [
                    {
                        'sport': 'cricket',
                        'eventId': '36371989',
                        'eventName': 'Sydney Thunder v Adelaide Strikers',
                        'marketId': '1.266369402',
                        'marketName': 'Match Odds',
                        'selectionId': '7591770',
                        'runnerName': 'Sydney Thunder',
                        'betSide': 'BACK',
                        'odds': 2.50,
                        'stake': 100,
                    }
                ]
            },
            format='json',
        )
        self.assertEqual(place.status_code, status.HTTP_201_CREATED)
        self.assertEqual(place.data['data']['wallet']['available_coins'], 900.0)

        with patch(
            'apps.sports.services.betting_service.BetfairVendorClient.get_betfair_results',
            return_value=[
                {
                    'marketId': '1.266369402',
                    'status': True,
                    'eventId': '36371989',
                    'winnerSelectionId': 7591770,
                    'isRefund': False,
                    'sport': 'Cricket',
                }
            ],
        ):
            settle = self.client.post('/api/sports/bets/settle/', {}, format='json')
            self.assertEqual(settle.status_code, status.HTTP_200_OK)
            self.assertEqual(settle.data['data']['settledCount'], 1)
            # 900 + (100 * 2.50) = 1150.00
            self.assertEqual(settle.data['data']['wallet']['available_coins'], 1150.0)

            # Second settle must not double-pay
            repeat = self.client.post('/api/sports/bets/settle/', {}, format='json')
            self.assertEqual(repeat.data['data']['settledCount'], 0)
            self.assertEqual(repeat.data['data']['wallet']['available_coins'], 1150.0)

        bet = SportsBet.objects.get(user=self.player)
        self.assertEqual(bet.status, SportsBet.BetStatus.WON)
        self.assertEqual(bet.payout_amount, Decimal('250.00'))

    def test_place_back_bet_loss_and_lay_bet_win(self):
        self.client.force_authenticate(user=self.player)
        # Back Team A (100 @ 2.0 -> risks 100) and Lay Team A (100 @ 1.50 -> risks 50 liability)
        place = self.client.post(
            '/api/sports/bets/place/',
            {
                'bets': [
                    {
                        'sport': 'football',
                        'eventId': '2022802',
                        'eventName': 'Arsenal v Chelsea',
                        'marketId': '1.258422584',
                        'marketName': 'Match Odds',
                        'selectionId': '101',
                        'runnerName': 'Arsenal',
                        'betSide': 'BACK',
                        'odds': 2.00,
                        'stake': 100,
                    },
                    {
                        'sport': 'football',
                        'eventId': '2022802',
                        'eventName': 'Arsenal v Chelsea',
                        'marketId': '1.258422584',
                        'marketName': 'Match Odds',
                        'selectionId': '101',
                        'runnerName': 'Arsenal',
                        'betSide': 'LAY',
                        'odds': 1.50,
                        'stake': 100,
                    },
                ]
            },
            format='json',
        )
        self.assertEqual(place.status_code, status.HTTP_201_CREATED)
        # Debited 100 + 50 = 150 -> 850.00 remaining
        self.assertEqual(place.data['data']['wallet']['available_coins'], 850.0)

        # Winner is selection 202 (Chelsea), NOT Arsenal (101)
        with patch(
            'apps.sports.services.betting_service.BetfairVendorClient.get_betfair_results',
            return_value=[
                {
                    'marketId': '1.258422584',
                    'status': True,
                    'eventId': '2022802',
                    'winnerSelectionId': 202,
                    'isRefund': False,
                }
            ],
        ):
            settle = self.client.post('/api/sports/bets/settle/', {}, format='json')
            self.assertEqual(settle.status_code, status.HTTP_200_OK)
            self.assertEqual(settle.data['data']['settledCount'], 2)
            # BACK loses (-100 stays lost), LAY wins (returns 50 liability + 100 stake = 150) => 850 + 150 = 1000.0
            self.assertEqual(settle.data['data']['wallet']['available_coins'], 1000.0)

    def test_fancy_bet_settlement_and_admin_permissions(self):
        self.client.force_authenticate(user=self.player)
        place = self.client.post(
            '/api/sports/bets/place/',
            {
                'sport': 'cricket',
                'eventId': '34917574',
                'eventName': 'IND v AUS',
                'marketId': '1.250049275',
                'marketName': 'Normal (Fancy)',
                'marketType': 'FANCY',
                'selectionId': 'fancy-6-over',
                'runnerName': '6 OVER RUNS IND(AUS VS IND)ADV',
                'betSide': 'BACK',
                'odds': 2.00,
                'lineValue': 45,
                'stake': 200,
            },
            format='json',
        )
        self.assertEqual(place.status_code, status.HTTP_201_CREATED)
        self.assertEqual(place.data['data']['wallet']['available_coins'], 800.0)

        # Non-admin cannot invoke admin settle
        forbidden = self.client.post(
            '/api/sports/admin/settle/',
            {'marketId': '1.250049275', 'decisionRun': 49},
            format='json',
        )
        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)

        with patch(
            'apps.sports.services.betting_service.BetfairVendorClient.get_fancy_result',
            return_value=[
                {
                    'eventId': '34917574',
                    'selectionId': 'fancy-6-over',
                    'fancyName': '6 OVER RUNS IND(AUS VS IND)ADV',
                    'decisionRun': 49,
                    'isDeclare': True,
                    'isCancel': False,
                }
            ],
        ):
            settle = self.client.post('/api/sports/bets/settle/', {}, format='json')
            self.assertEqual(settle.data['data']['settledCount'], 1)
            # 49 >= 45 => WIN: 800 + 400 = 1200.00
            self.assertEqual(settle.data['data']['wallet']['available_coins'], 1200.0)

    def test_void_refund_restores_coins(self):
        self.client.force_authenticate(user=self.player)
        self.client.post(
            '/api/sports/bets/place/',
            {
                'sport': 'tennis',
                'eventId': '36439565',
                'eventName': 'Strombachs v Fitriadi',
                'marketId': '1.999999',
                'marketName': 'Match Odds',
                'selectionId': '555',
                'runnerName': 'Strombachs',
                'betSide': 'BACK',
                'odds': 1.80,
                'stake': 300,
            },
            format='json',
        )
        self.assertEqual(
            WalletService.get_or_create_wallet(self.player).available_coins,
            Decimal('700.00'),
        )

        self.client.force_authenticate(user=self.admin)
        refund = self.client.post(
            '/api/sports/admin/settle/',
            {'marketId': '1.999999', 'isRefund': True},
            format='json',
        )
        self.assertEqual(refund.status_code, status.HTTP_200_OK)
        self.assertEqual(refund.data['data']['settledCount'], 1)
        self.assertEqual(
            WalletService.get_or_create_wallet(self.player).available_coins,
            Decimal('1000.00'),
        )

