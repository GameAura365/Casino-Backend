"""
Integration & API Tests for Real Money Rummy:
- Room Join, Wallet Deduction, Capacity & Balance Validation
- Game Start, Card Deal, Draw, Discard, Drop, Declare
- Atomic Settlement, Commission Deduction, Idempotency & Wallet History
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from apps.games.rummy.models import RummyGameSession, RummyPlayerGame, RummyRoom
from apps.games.rummy.services import RummySettlementService
from apps.wallets.models import WalletTransaction
from apps.wallets.services import WalletService

User = get_user_model()


class RummyEndToEndTests(TestCase):
    def setUp(self):
        self.p1 = User.objects.create_user(
            username='rummy_p1',
            email='rummy_p1@example.com',
            phone='9000000001',
            password='Password123!',
            must_change_password=False,
        )
        self.p2 = User.objects.create_user(
            username='rummy_p2',
            email='rummy_p2@example.com',
            phone='9000000002',
            password='Password123!',
            must_change_password=False,
        )
        WalletService.credit_coins(self.p1, Decimal('1000.00'), description='Test seed p1')
        WalletService.credit_coins(self.p2, Decimal('1000.00'), description='Test seed p2')

        self.room = RummyRoom.objects.create(
            room_name='VIP Rummy Table',
            min_bet=Decimal('50.00'),
            max_bet=Decimal('500.00'),
            min_players=2,
            max_players=4,
            commission_rate=Decimal('0.1000'),
            turn_seconds=30,
        )

        self.c1 = APIClient()
        self.c2 = APIClient()
        self.c1.force_authenticate(user=self.p1)
        self.c2.force_authenticate(user=self.p2)

    def test_join_start_draw_discard_declare_and_settlement(self):
        # 1. Invalid bet rejected
        bad_bet = self.c1.post('/api/rooms/join', {'room_id': str(self.room.id), 'bet_amount': '10.00'}, format='json')
        self.assertEqual(bad_bet.status_code, 400)

        # 2. Both players join with 100 coins each
        r1 = self.c1.post('/api/rooms/join', {'room_id': str(self.room.id), 'bet_amount': '100.00'}, format='json')
        self.assertEqual(r1.status_code, 200)
        game_id = r1.data['data']['game_id']
        self.assertEqual(Decimal(r1.data['data']['wallet_balance']), Decimal('900.00'))

        # Duplicate join rejected
        dup = self.c1.post('/api/rooms/join', {'room_id': str(self.room.id), 'bet_amount': '100.00'}, format='json')
        self.assertEqual(dup.status_code, 409)

        r2 = self.c2.post('/api/rooms/join', {'room_id': str(self.room.id), 'bet_amount': '100.00'}, format='json')
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(Decimal(r2.data['data']['pot_amount']), Decimal('200.00'))

        # 3. Start game
        start_resp = self.c1.post('/api/game/start', {'game_id': game_id}, format='json')
        self.assertEqual(start_resp.status_code, 200)
        self.assertEqual(start_resp.data['data']['status'], 'ACTIVE')

        # 4. Check status & 13 cards dealt
        st1 = self.c1.get(f'/api/game/status?game_id={game_id}')
        self.assertEqual(st1.status_code, 200)
        self.assertEqual(len(st1.data['data']['my_cards']), 13)

        # Out-of-turn draw rejected for p2
        bad_turn = self.c2.post('/api/game/draw-card', {'game_id': game_id, 'source': 'closed'}, format='json')
        self.assertEqual(bad_turn.status_code, 403)

        # 5. p1 draws from closed pile, then discards 1 card
        draw_resp = self.c1.post('/api/game/draw-card', {'game_id': game_id, 'source': 'closed'}, format='json')
        self.assertEqual(draw_resp.status_code, 200)
        self.assertEqual(len(draw_resp.data['data']['cards']), 14)

        card_to_discard = draw_resp.data['data']['cards'][0]
        disc_resp = self.c1.post('/api/game/discard-card', {'game_id': game_id, 'card': card_to_discard}, format='json')
        self.assertEqual(disc_resp.status_code, 200)
        self.assertEqual(disc_resp.data['data']['current_turn'], self.p2.id)

        # 6. Give p2 a valid 13-card Rummy hand and declare
        valid_groups = [
            ['A_SPADES', '2_SPADES', '3_SPADES'],
            ['4_HEARTS', '5_HEARTS', '6_HEARTS'],
            ['7_DIAMONDS', '8_DIAMONDS', '9_DIAMONDS'],
            ['K_SPADES', 'K_HEARTS', 'K_CLUBS', 'K_DIAMONDS'],
        ]
        pg2 = RummyPlayerGame.objects.get(game_id=game_id, user=self.p2)
        pg2.cards = [c for g in valid_groups for c in g]
        pg2.save(update_fields=['cards'])

        decl_resp = self.c2.post(
            '/api/game/declare',
            {'game_id': game_id, 'groups': valid_groups},
            format='json',
        )
        self.assertEqual(decl_resp.status_code, 200)
        self.assertEqual(decl_resp.data['data']['winner_id'], self.p2.id)
        # Pot = 200, 10% commission = 20, winning = 180
        self.assertEqual(Decimal(decl_resp.data['data']['winning_amount']), Decimal('180.00'))

        # 7. Verify wallet balance & history & idempotent settlement
        bal2 = self.c2.get('/api/wallet/balance')
        self.assertEqual(bal2.status_code, 200)
        self.assertEqual(Decimal(bal2.data['data']['wallet_balance']), Decimal('1080.00'))

        hist2 = self.c2.get('/api/wallet/history')
        self.assertEqual(hist2.status_code, 200)
        self.assertGreaterEqual(len(hist2.data['transactions']), 3)

        # Idempotent settlement call must NOT double-credit
        RummySettlementService.settle_game(game_id, self.p2)
        bal2_after = self.c2.get('/api/wallet/balance')
        self.assertEqual(Decimal(bal2_after.data['data']['wallet_balance']), Decimal('1080.00'))

        # 8. Game result endpoint
        res_resp = self.c1.get(f'/api/game/result?game_id={game_id}')
        self.assertEqual(res_resp.status_code, 200)
        self.assertEqual(res_resp.data['data']['winner_id'], self.p2.id)

    def test_drop_awards_remaining_player(self):
        r1 = self.c1.post('/api/rooms/join', {'room_id': str(self.room.id), 'bet_amount': '100.00'}, format='json')
        game_id = r1.data['data']['game_id']
        self.c2.post('/api/rooms/join', {'room_id': str(self.room.id), 'bet_amount': '100.00'}, format='json')
        self.c1.post('/api/game/start', {'game_id': game_id}, format='json')

        drop_resp = self.c1.post('/api/game/drop', {'game_id': game_id}, format='json')
        self.assertEqual(drop_resp.status_code, 200)
        self.assertTrue(drop_resp.data['data']['game_completed'])
        self.assertEqual(drop_resp.data['data']['result']['winner_id'], self.p2.id)
        self.assertEqual(RummyGameSession.objects.get(id=game_id).status, RummyGameSession.Status.COMPLETED)

    def test_table_buy_in_respects_available_balance(self):
        wallet = WalletService.get_or_create_wallet(self.p1)
        wallet.available_coins = Decimal('15.00')
        wallet.save(update_fields=['available_coins', 'updated_at'])

        over_balance = self.c1.post(
            '/api/rummy/table/buy-in/',
            {'bet_amount': '16', 'round_id': 'TEST-OVER-BALANCE'},
            format='json',
        )
        self.assertEqual(over_balance.status_code, 400)
        self.assertIn('available Rummy balance is 15.00', over_balance.data['message'])

        exact_balance = self.c1.post(
            '/api/rummy/table/buy-in/',
            {'bet_amount': '15', 'round_id': 'TEST-EXACT-BALANCE'},
            format='json',
        )
        self.assertEqual(exact_balance.status_code, 200)
        self.assertEqual(Decimal(str(exact_balance.data['data']['wallet_balance'])), Decimal('0.00'))

        wallet.refresh_from_db()
        self.assertEqual(wallet.available_coins, Decimal('0.00'))

