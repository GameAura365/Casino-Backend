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

    def test_solo_player_plays_with_bots_and_invalid_finish_is_rejected(self):
        # One real player is a valid table (the other five seats are bots).
        r1 = self.c1.post(
            '/api/rummy/table/buy-in/',
            {'bet_amount': '100', 'round_id': 'RUMMY-SOLO-1'},
            format='json',
        )
        self.assertEqual(r1.status_code, 200)
        self.assertTrue(r1.data['data']['ready'])
        self.assertEqual(r1.data['data']['human_count'], 1)
        game_id = r1.data['data']['game_id']

        # A solo player may draw and play normally.
        draw = self.c1.post(
            '/api/rummy/table/action/',
            {'game_id': game_id, 'action': 'draw_closed'},
            format='json',
        )
        self.assertEqual(draw.status_code, 200)
        self.assertTrue(draw.data['success'])

        # An invalid finish is rejected and no coins move.
        wallet_before = WalletService.get_or_create_wallet(self.p1)
        before_balance = wallet_before.available_coins
        invalid_groups = [[
            'A_SPADES', '2_HEARTS', '3_CLUBS', '4_DIAMONDS', '5_SPADES',
            '6_HEARTS', '7_CLUBS', '8_DIAMONDS', '9_SPADES', '10_HEARTS',
            'J_CLUBS', 'Q_DIAMONDS', 'K_SPADES',
        ]]
        invalid = self.c1.post(
            '/api/rummy/table/action/',
            {
                'game_id': game_id,
                'action': 'declare',
                'wild_joker': '2_CLUBS',
                'groups': invalid_groups,
            },
            format='json',
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.data['code'], 'INVALID_DECLARATION')
        wallet_before.refresh_from_db()
        self.assertEqual(wallet_before.available_coins, before_balance)

        # A valid finish is accepted and settles the pot server-side.
        valid_groups = [
            ['A_SPADES', '2_SPADES', '3_SPADES'],
            ['4_HEARTS', '5_HEARTS', '6_HEARTS'],
            ['7_DIAMONDS', '8_DIAMONDS', '9_DIAMONDS'],
            ['K_SPADES', 'K_HEARTS', 'K_CLUBS', 'K_DIAMONDS'],
        ]
        valid = self.c1.post(
            '/api/rummy/table/action/',
            {
                'game_id': game_id,
                'action': 'declare',
                'wild_joker': '2_CLUBS',
                'groups': valid_groups,
            },
            format='json',
        )
        self.assertEqual(valid.status_code, 200)
        self.assertTrue(valid.data['data']['valid'])
        # 6-seat solo-vs-bots table: 6 x 100 stake = 600 pot minus 10% commission = 540 payout.
        self.assertEqual(Decimal(str(valid.data['data']['winning_amount'])), Decimal('540.00'))
        self.assertEqual(Decimal(str(valid.data['data']['wallet_balance'])), Decimal('1440.00'))

        # settle-win can only confirm the server-validated result, never invent one.
        no_game = self.c1.post(
            '/api/rummy/table/settle-win/',
            {'round_id': 'RUMMY-SOLO-1', 'win_amount': '99999'},
            format='json',
        )
        self.assertEqual(no_game.status_code, 400)

        settle = self.c1.post(
            '/api/rummy/table/settle-win/',
            {'game_id': game_id, 'round_id': 'RUMMY-SOLO-1', 'win_amount': '99999'},
            format='json',
        )
        self.assertEqual(settle.status_code, 200)
        self.assertTrue(settle.data['data']['already_settled'])
        self.assertEqual(Decimal(str(settle.data['data']['wallet_balance'])), Decimal('1440.00'))

    def test_settle_win_validates_the_hand_before_paying(self):
        r1 = self.c1.post(
            '/api/rummy/table/buy-in/',
            {'bet_amount': '100', 'round_id': 'RUMMY-SETTLE-1'},
            format='json',
        )
        self.assertEqual(r1.status_code, 200)
        game_id = r1.data['data']['game_id']

        r2 = self.c2.post(
            '/api/rummy/table/buy-in/',
            {'bet_amount': '100', 'round_id': 'RUMMY-SETTLE-2'},
            format='json',
        )
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.data['data']['ready'])

        wallet = WalletService.get_or_create_wallet(self.p1)
        starting_balance = wallet.available_coins

        # Forging a win amount without a valid hand is rejected and pays nothing.
        forged = self.c1.post(
            '/api/rummy/table/settle-win/',
            {'game_id': game_id, 'win_amount': '99999'},
            format='json',
        )
        self.assertEqual(forged.status_code, 400)
        self.assertEqual(forged.data['code'], 'INVALID_DECLARATION')
        wallet.refresh_from_db()
        self.assertEqual(wallet.available_coins, starting_balance)

        # A server-validated hand settles the pot at the server-computed payout.
        valid_groups = [
            ['A_SPADES', '2_SPADES', '3_SPADES'],
            ['4_HEARTS', '5_HEARTS', '6_HEARTS'],
            ['7_DIAMONDS', '8_DIAMONDS', '9_DIAMONDS'],
            ['K_SPADES', 'K_HEARTS', 'K_CLUBS', 'K_DIAMONDS'],
        ]
        settled = self.c1.post(
            '/api/rummy/table/settle-win/',
            {
                'game_id': game_id,
                'groups': valid_groups,
                'wild_joker': '2_CLUBS',
            },
            format='json',
        )
        self.assertEqual(settled.status_code, 200)
        self.assertEqual(Decimal(str(settled.data['data']['gross_payout'])), Decimal('180.00'))
        self.assertFalse(settled.data['data']['already_settled'])

        # Replaying the same settlement is idempotent.
        replay = self.c1.post(
            '/api/rummy/table/settle-win/',
            {'game_id': game_id},
            format='json',
        )
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.data['data']['already_settled'])
        wallet.refresh_from_db()
        self.assertEqual(wallet.available_coins, Decimal('1080.00'))

    def test_forfeit_closes_the_round_and_next_buy_in_charges_again(self):
        first = self.c1.post(
            '/api/rummy/table/buy-in/',
            {'bet_amount': '100', 'round_id': 'RUMMY-FORFEIT-1'},
            format='json',
        )
        self.assertEqual(first.status_code, 200)
        first_game_id = first.data['data']['game_id']
        wallet = WalletService.get_or_create_wallet(self.p1)
        self.assertEqual(wallet.available_coins, Decimal('900.00'))

        # Forfeiting settles the session with no winner and pays nobody.
        forfeit = self.c1.post(
            '/api/rummy/table/action/',
            {'game_id': first_game_id, 'action': 'forfeit'},
            format='json',
        )
        self.assertEqual(forfeit.status_code, 200)
        self.assertTrue(forfeit.data['data']['settled'])
        wallet.refresh_from_db()
        self.assertEqual(wallet.available_coins, Decimal('900.00'))

        game = RummyGameSession.objects.get(id=first_game_id)
        self.assertTrue(game.is_settled)
        self.assertIsNone(game.winner_id)

        # The closed session cannot be reused: the next buy-in is a new game
        # and debits the stake again.
        second = self.c1.post(
            '/api/rummy/table/buy-in/',
            {'bet_amount': '100', 'round_id': 'RUMMY-FORFEIT-2'},
            format='json',
        )
        self.assertEqual(second.status_code, 200)
        self.assertNotEqual(second.data['data']['game_id'], first_game_id)
        wallet.refresh_from_db()
        self.assertEqual(wallet.available_coins, Decimal('800.00'))

    def test_table_payload_includes_bot_opponent_and_check_declare_and_drop(self):
        join = self.c1.post(
            '/api/rummy/table/buy-in/',
            {'bet_amount': '100', 'round_id': 'RUMMY-CHECK-1'},
            format='json',
        )
        self.assertEqual(join.status_code, 200)
        data = join.data['data']
        self.assertGreaterEqual(data['players_count'], 2)
        self.assertGreaterEqual(data['bots_count'], 1)
        self.assertTrue(data['ready'])
        game_id = data['game_id']

        invalid_groups = [[
            'A_SPADES', '2_HEARTS', '3_CLUBS', '4_DIAMONDS', '5_SPADES',
            '6_HEARTS', '7_CLUBS', '8_DIAMONDS', '9_SPADES', '10_HEARTS',
            'J_CLUBS', 'Q_DIAMONDS', 'K_SPADES',
        ]]
        chk_bad = self.c1.post(
            '/api/rummy/table/check-declare/',
            {'game_id': game_id, 'wild_joker': '2_CLUBS', 'groups': invalid_groups},
            format='json',
        )
        self.assertEqual(chk_bad.status_code, 200)
        self.assertFalse(chk_bad.data['data']['valid'])
        self.assertFalse(RummyGameSession.objects.get(id=game_id).is_settled)

        valid_groups = [
            ['A_SPADES', '2_SPADES', '3_SPADES'],
            ['4_HEARTS', '5_HEARTS', '6_HEARTS'],
            ['7_DIAMONDS', '8_DIAMONDS', '9_DIAMONDS'],
            ['K_SPADES', 'K_HEARTS', 'K_CLUBS', 'K_DIAMONDS'],
        ]
        chk_ok = self.c1.post(
            '/api/rummy/table/check-declare/',
            {'game_id': game_id, 'wild_joker': '2_CLUBS', 'groups': valid_groups},
            format='json',
        )
        self.assertEqual(chk_ok.status_code, 200)
        self.assertTrue(chk_ok.data['data']['valid'])
        self.assertGreaterEqual(chk_ok.data['data']['pure_sequences'], 1)
        self.assertGreaterEqual(chk_ok.data['data']['total_sequences'], 2)
        # Non-mutating check must NOT settle yet.
        self.assertFalse(RummyGameSession.objects.get(id=game_id).is_settled)

        # Dropping closes and settles the session so no single user plays dangling.
        drop = self.c1.post(
            '/api/rummy/table/action/',
            {'game_id': game_id, 'action': 'drop'},
            format='json',
        )
        self.assertEqual(drop.status_code, 200)
        self.assertTrue(drop.data['data']['settled'])
        self.assertTrue(RummyGameSession.objects.get(id=game_id).is_settled)

    def test_solo_pool_split_credits_half_prize_pool_once(self):
        join = self.c1.post(
            '/api/rummy/table/buy-in/',
            {'bet_amount': '50', 'round_id': 'RUMMY-SPLIT-1'},
            format='json',
        )
        self.assertEqual(join.status_code, 200)
        game_id = join.data['data']['game_id']
        self.assertEqual(Decimal(str(join.data['data']['prize_pool'])), Decimal('270.00'))
        self.assertEqual(Decimal(str(join.data['data']['wallet_balance'])), Decimal('950.00'))

        split_resp = self.c1.post(
            '/api/rummy/table/action/',
            {'game_id': game_id, 'action': 'split'},
            format='json',
        )
        self.assertEqual(split_resp.status_code, 200)
        # Half of 6-seat prize pool (270 / 2 = 135.00) credited to wallet: 950 + 135 = 1085.00.
        self.assertEqual(Decimal(str(split_resp.data['data']['winning_amount'])), Decimal('135.00'))
        self.assertEqual(Decimal(str(split_resp.data['data']['wallet_balance'])), Decimal('1085.00'))

        wallet = WalletService.get_or_create_wallet(self.p1)
        self.assertEqual(wallet.available_coins, Decimal('1085.00'))

        # Replay split on the same settled game is blocked with 409 Conflict.
        replay = self.c1.post(
            '/api/rummy/table/action/',
            {'game_id': game_id, 'action': 'split'},
            format='json',
        )
        self.assertEqual(replay.status_code, 409)
        wallet.refresh_from_db()
        self.assertEqual(wallet.available_coins, Decimal('1085.00'))

    def test_declare_action_idempotent_for_winner_and_409_after_forfeit(self):
        join = self.c1.post(
            '/api/rummy/table/buy-in/',
            {'bet_amount': '100', 'round_id': 'RUMMY-DECL-IDEMP-1'},
            format='json',
        )
        self.assertEqual(join.status_code, 200)
        game_id = join.data['data']['game_id']

        valid_groups = [
            ['A_SPADES', '2_SPADES', '3_SPADES'],
            ['4_HEARTS', '5_HEARTS', '6_HEARTS'],
            ['7_DIAMONDS', '8_DIAMONDS', '9_DIAMONDS'],
            ['K_SPADES', 'K_HEARTS', 'K_CLUBS', 'K_DIAMONDS'],
        ]
        first = self.c1.post(
            '/api/rummy/table/action/',
            {
                'game_id': game_id,
                'action': 'declare',
                'groups': valid_groups,
                'wild_joker': '2_CLUBS',
            },
            format='json',
        )
        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.data['data']['valid'])
        balance_after_win = Decimal(str(first.data['data']['wallet_balance']))

        # Replay/concurrent declare by the same winner succeeds idempotently without double payout.
        replay = self.c1.post(
            '/api/rummy/table/action/',
            {
                'game_id': game_id,
                'action': 'declare',
                'groups': valid_groups,
                'wild_joker': '2_CLUBS',
            },
            format='json',
        )
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.data['data']['already_settled'])
        self.assertEqual(Decimal(str(replay.data['data']['wallet_balance'])), balance_after_win)

        # New buy-in after a forfeit creates a fresh game session.
        second_join = self.c1.post(
            '/api/rummy/table/buy-in/',
            {'bet_amount': '50', 'round_id': 'RUMMY-DECL-IDEMP-2', 'previous_game_id': game_id},
            format='json',
        )
        self.assertEqual(second_join.status_code, 200)
        second_game_id = second_join.data['data']['game_id']
        self.assertNotEqual(second_game_id, game_id)

        self.c1.post('/api/rummy/table/action/', {'game_id': second_game_id, 'action': 'forfeit'}, format='json')
        after_forfeit = self.c1.post(
            '/api/rummy/table/action/',
            {
                'game_id': second_game_id,
                'action': 'declare',
                'groups': valid_groups,
                'wild_joker': '2_CLUBS',
            },
            format='json',
        )
        self.assertEqual(after_forfeit.status_code, 409)
        self.assertEqual(after_forfeit.data['code'], 'ROUND_ALREADY_SETTLED')

    def test_rummy_2_bot_1_user_match_plan_cycle_and_bot_declare(self):
        valid_groups = [
            ['A_SPADES', '2_SPADES', '3_SPADES'],
            ['4_HEARTS', '5_HEARTS', '6_HEARTS'],
            ['7_DIAMONDS', '8_DIAMONDS', '9_DIAMONDS'],
            ['K_SPADES', 'K_HEARTS', 'K_CLUBS', 'K_DIAMONDS'],
        ]
        wallet = WalletService.get_or_create_wallet(self.p1)
        wallet.available_coins = Decimal('5000.00')
        wallet.save(update_fields=['available_coins', 'updated_at'])

        expected_cycle = ['BOT', 'BOT', 'USER', 'BOT', 'BOT', 'USER']
        observed = []

        for idx, expected_winner in enumerate(expected_cycle, start=1):
            buy_in = self.c1.post(
                '/api/rummy/table/buy-in/',
                {'bet_amount': '100', 'round_id': f'RUMMY-CYCLE-{idx}'},
                format='json',
            )
            self.assertEqual(buy_in.status_code, 200)
            data = buy_in.data['data']
            game_id = data['game_id']
            observed.append(data['scheduled_winner'])
            self.assertEqual(data['match_plan']['rule'], '2_BOT_1_USER')
            self.assertEqual(data['match_plan']['cycle_length'], 3)

            # Idempotent retry & status/match-plan lookup must keep the exact same round plan.
            retry = self.c1.post(
                '/api/rummy/table/buy-in/',
                {'bet_amount': '100', 'round_id': f'RUMMY-CYCLE-{idx}'},
                format='json',
            )
            self.assertEqual(retry.status_code, 200)
            self.assertEqual(retry.data['data']['game_id'], game_id)
            self.assertEqual(retry.data['data']['match_plan']['pattern_round'], data['match_plan']['pattern_round'])

            plan_res = self.c1.get(f'/api/rummy/match-plan/?game_id={game_id}')
            self.assertEqual(plan_res.status_code, 200)
            self.assertEqual(plan_res.data['data']['scheduled_winner'], expected_winner)

            if expected_winner == 'BOT':
                bot_res = self.c1.post(
                    '/api/rummy/table/action/',
                    {'game_id': game_id, 'action': 'bot_declare'},
                    format='json',
                )
                self.assertEqual(bot_res.status_code, 200)
                self.assertEqual(bot_res.data['data']['winner'], 'bot')
                self.assertTrue(bot_res.data['data']['settled'])
            else:
                user_res = self.c1.post(
                    '/api/rummy/table/action/',
                    {
                        'game_id': game_id,
                        'action': 'declare',
                        'groups': valid_groups,
                        'wild_joker': '2_CLUBS',
                    },
                    format='json',
                )
                self.assertEqual(user_res.status_code, 200)
                self.assertTrue(user_res.data['data']['valid'])

        self.assertEqual(observed, expected_cycle)


