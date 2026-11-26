from decimal import Decimal
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.wallets.models import Wallet, WalletTransaction
from apps.games.teenpatti.constants import HandRank, TeenPattiPlayerStatus, TeenPattiRoundStatus
from apps.games.teenpatti.models import TeenPattiRoom, TeenPattiPlayerHand, TeenPattiGameResult
from apps.games.teenpatti.utils import evaluate_hand, compare_hands, encrypt_cards, decrypt_cards

User = get_user_model()


def _c(rank: str, value: int, suit: str = 'spades'):
    return {'rank': rank, 'value': value, 'suit': suit, 'symbol': '♠'}


class TeenPattiHandRankingTests(TestCase):
    def test_all_six_hand_rankings_and_comparisons(self):
        trail = [_c('A', 14, 'spades'), _c('A', 14, 'hearts'), _c('A', 14, 'clubs')]
        pure_seq = [_c('A', 14, 'hearts'), _c('K', 13, 'hearts'), _c('Q', 12, 'hearts')]
        pure_seq_a23 = [_c('A', 14, 'clubs'), _c('2', 2, 'clubs'), _c('3', 3, 'clubs')]
        seq = [_c('10', 10, 'spades'), _c('9', 9, 'hearts'), _c('8', 8, 'clubs')]
        color = [_c('K', 13, 'diamonds'), _c('9', 9, 'diamonds'), _c('4', 4, 'diamonds')]
        pair = [_c('J', 11, 'spades'), _c('J', 11, 'hearts'), _c('5', 5, 'clubs')]
        high = [_c('A', 14, 'spades'), _c('9', 9, 'hearts'), _c('4', 4, 'clubs')]

        self.assertEqual(evaluate_hand(trail)[0], HandRank.TRAIL)
        self.assertEqual(evaluate_hand(pure_seq)[0], HandRank.PURE_SEQUENCE)
        self.assertEqual(evaluate_hand(seq)[0], HandRank.SEQUENCE)
        self.assertEqual(evaluate_hand(color)[0], HandRank.COLOR)
        self.assertEqual(evaluate_hand(pair)[0], HandRank.PAIR)
        self.assertEqual(evaluate_hand(high)[0], HandRank.HIGH_CARD)

        self.assertEqual(compare_hands(trail, pure_seq), 1)
        self.assertEqual(compare_hands(pure_seq, pure_seq_a23), 1)
        self.assertEqual(compare_hands(pure_seq_a23, seq), 1)
        self.assertEqual(compare_hands(seq, color), 1)
        self.assertEqual(compare_hands(color, pair), 1)
        self.assertEqual(compare_hands(pair, high), 1)

    def test_card_encryption_roundtrip(self):
        cards = [_c('A', 14, 'spades'), _c('K', 13, 'hearts'), _c('Q', 12, 'clubs')]
        enc = encrypt_cards(cards)
        self.assertNotIn('spades', enc)
        self.assertEqual(decrypt_cards(enc), cards)


class TeenPattiGameplayAndWalletTests(TestCase):
    def setUp(self):
        self.users = []
        self.clients = []
        for idx in range(3):
            u = User.objects.create_user(
                username=f'tp_p{idx+1}',
                email=f'tp_p{idx+1}@example.com',
                phone=f'988000110{idx+1}',
                password='User@123',
                role='USER',
            )
            w, _ = Wallet.objects.get_or_create(user=u, defaults={'available_coins': Decimal('2000.00')})
            w.available_coins = Decimal('2000.00')
            w.locked_coins = Decimal('0.00')
            w.save()
            c = APIClient()
            token = str(RefreshToken.for_user(u).access_token)
            c.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
            self.users.append(u)
            self.clients.append(c)

        self.room = TeenPattiRoom.objects.create(
            room_code='TP-TEST-01',
            name='Test Table',
            boot_amount=Decimal('100.00'),
            min_bet=Decimal('100.00'),
            max_bet=Decimal('5000.00'),
        )

    def test_full_2_player_flow_blind_seen_call_raise_show_and_settlement(self):
        c1, c2 = self.clients[0], self.clients[1]
        u1, u2 = self.users[0], self.users[1]

        # Join room
        self.assertEqual(c1.post('/api/teenpatti/join-room/', {'room_id': self.room.id}, format='json').status_code, 200)
        self.assertEqual(c2.post('/api/teenpatti/join-room/', {'room_id': self.room.id}, format='json').status_code, 200)
        # Duplicate join rejected
        self.assertEqual(c1.post('/api/teenpatti/join-room/', {'room_id': self.room.id}, format='json').status_code, 400)

        # Initial bets (100 each) -> Wallet locked check
        b1 = c1.post('/api/teenpatti/place-bet/', {'room_id': self.room.id, 'amount': 100, 'idempotency_key': 'k1'}, format='json')
        self.assertEqual(b1.status_code, 201)
        self.assertEqual(b1.data['data']['wallet_balance'], 1900.0)
        self.assertEqual(b1.data['data']['locked_balance'], 100.0)
        round_id = b1.data['data']['round_id']

        # Duplicate idempotency key returns idempotent response without double charge
        b1_dup = c1.post('/api/teenpatti/place-bet/', {'room_id': self.room.id, 'amount': 100, 'idempotency_key': 'k1'}, format='json')
        self.assertTrue(b1_dup.data['data']['duplicate'])

        b2 = c2.post('/api/teenpatti/place-bet/', {'room_id': self.room.id, 'round_id': round_id, 'amount': 100}, format='json')
        self.assertEqual(b2.status_code, 201)
        self.assertEqual(b2.data['data']['pot_amount'], 200.0)

        # Deal cards
        deal = c1.post('/api/teenpatti/deal/', {'room_id': self.room.id}, format='json')
        self.assertEqual(deal.status_code, 200)

        # Override hands deterministically: u1 gets Trail (AAA), u2 gets High Card
        p1_hand = TeenPattiPlayerHand.objects.get(player__user=u1, player__round_id=round_id)
        p2_hand = TeenPattiPlayerHand.objects.get(player__user=u2, player__round_id=round_id)
        p1_hand.encrypted_cards = encrypt_cards([_c('A', 14, 'spades'), _c('A', 14, 'hearts'), _c('A', 14, 'clubs')])
        p1_hand.hand_rank = HandRank.TRAIL
        p1_hand.hand_label = 'Trail (A)'
        p1_hand.save()
        p2_hand.encrypted_cards = encrypt_cards([_c('K', 13, 'spades'), _c('9', 9, 'hearts'), _c('2', 2, 'clubs')])
        p2_hand.hand_rank = HandRank.HIGH_CARD
        p2_hand.hand_label = 'High Card'
        p2_hand.save()

        # Player 1 calls Blind (100)
        call1 = c1.post('/api/teenpatti/call/', {'round_id': round_id}, format='json')
        self.assertEqual(call1.status_code, 200)
        self.assertEqual(call1.data['data']['call_amount'], 100.0)

        # Player 2 sees cards -> becomes Seen -> Call becomes 200, Raise must be > 200
        see2 = c2.post('/api/teenpatti/see-cards/', {'round_id': round_id}, format='json')
        self.assertEqual(see2.status_code, 200)
        self.assertTrue(see2.data['data']['is_seen'])
        self.assertEqual(see2.data['data']['next_call_amount'], 200.0)

        # Player 2 raises 400 (base bet becomes 200)
        raise2 = c2.post('/api/teenpatti/raise/', {'round_id': round_id, 'amount': 400}, format='json')
        self.assertEqual(raise2.status_code, 200)
        self.assertEqual(raise2.data['data']['current_bet'], 200.0)

        # Player 1 calls Show (Blind = 200) -> Pot = 200 + 100 + 400 + 200 = 900 -> u1 wins 900!
        show1 = c1.post('/api/teenpatti/show/', {'round_id': round_id}, format='json')
        self.assertEqual(show1.status_code, 200)
        self.assertEqual(show1.data['data']['winner_username'], u1.username)
        self.assertEqual(show1.data['data']['pot_amount'], 900.0)

        # Verify ACID wallet balances & 0 locked_coins
        w1 = Wallet.objects.get(user=u1)
        w2 = Wallet.objects.get(user=u2)
        self.assertEqual(w1.locked_coins, Decimal('0.00'))
        self.assertEqual(w2.locked_coins, Decimal('0.00'))
        # u1 started 2000, bet 100+100+200=400, won 900 -> 2500
        self.assertEqual(w1.available_coins, Decimal('2500.00'))
        # u2 started 2000, bet 100+400=500 -> 1500
        self.assertEqual(w2.available_coins, Decimal('1500.00'))
        self.assertTrue(TeenPattiGameResult.objects.filter(round_id=round_id).exists())

    def test_3_player_sideshow_and_pack_autowin(self):
        c1, c2, c3 = self.clients
        u1, u2, u3 = self.users

        for c in (c1, c2, c3):
            c.post('/api/teenpatti/join-room/', {'room_id': self.room.id}, format='json')
            c.post('/api/teenpatti/place-bet/', {'room_id': self.room.id, 'amount': 100}, format='json')

        deal = c1.post('/api/teenpatti/deal/', {'room_id': self.room.id}, format='json')
        round_id = deal.data['data']['round_id']

        # Make u1 & u2 Seen
        c1.post('/api/teenpatti/see-cards/', {'round_id': round_id}, format='json')
        c2.post('/api/teenpatti/see-cards/', {'round_id': round_id}, format='json')

        # u1 requests Side Show against u2
        ss_req = c1.post('/api/teenpatti/side-show/', {'round_id': round_id, 'action': 'REQUEST', 'target_user_id': u2.id}, format='json')
        self.assertEqual(ss_req.status_code, 200)
        req_id = ss_req.data['data']['request_id']

        # u2 accepts Side Show -> lower hand packed automatically
        ss_acc = c2.post('/api/teenpatti/side-show/', {'round_id': round_id, 'action': 'ACCEPT', 'request_id': req_id}, format='json')
        self.assertEqual(ss_acc.status_code, 200)

        # Remaining active players = 2; one more pack triggers automatic winner
        c3.post('/api/teenpatti/pack/', {'round_id': round_id}, format='json')
        state = c1.get(f'/api/teenpatti/game-state/?round_id={round_id}')
        self.assertEqual(state.data['data']['status'], TeenPattiRoundStatus.COMPLETED)

