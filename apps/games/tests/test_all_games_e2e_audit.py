"""
End-to-End API Audit & Integration Tests for all 5 Casino Games + Admin Panel APIs:
1. Dragon Tiger
2. Andar Bahar
3. Lucky 7
4. Teen Patti
5. Rummy
6. Unified Admin Casino Management & Wallet Transactions
"""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.games.dragon_tiger.models import DragonTigerRound
from apps.games.dragon_tiger.services import DragonTigerSyncService
from apps.games.models import Game
from apps.games.rummy.models import RummyRoom
from apps.wallets.models import WalletTransaction
from apps.wallets.services import WalletService

User = get_user_model()


@override_settings(API_LOG_LEVEL='INFO')
class AllCasinoGamesE2EAuditTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='audit_admin',
            email='audit_admin@test.local',
            phone='9000000001',
            password='AuditPassword123!',
            role='ADMIN',
            is_staff=True,
            is_superuser=True,
        )
        self.player1 = User.objects.create_user(
            username='audit_player1',
            email='audit_player1@test.local',
            phone='9000000002',
            password='AuditPassword123!',
            role='USER',
        )
        self.player2 = User.objects.create_user(
            username='audit_player2',
            email='audit_player2@test.local',
            phone='9000000003',
            password='AuditPassword123!',
            role='USER',
        )
        WalletService.credit_coins(
            user=self.player1,
            amount=Decimal('10000.00'),
            category=WalletTransaction.Category.AGENT_TRANSFER,
            reference_id='AUDIT-SEED-1',
            description='Audit seed balance',
        )
        WalletService.credit_coins(
            user=self.player2,
            amount=Decimal('10000.00'),
            category=WalletTransaction.Category.AGENT_TRANSFER,
            reference_id='AUDIT-SEED-2',
            description='Audit seed balance',
        )

        # Seed Game catalog entries
        for slug, title, gtype in [
            ('dragon-tiger', 'Dragon Tiger', Game.GameType.CUSTOM),
            ('andhra_bhar', 'Andar Bahar', Game.GameType.CUSTOM),
            ('lucky-7', 'Lucky 7', Game.GameType.CUSTOM),
            ('teenpatti', 'Teen Patti', Game.GameType.TEEN_PATTI),
            ('rummy', '13-Card Rummy', Game.GameType.RUMMY),
        ]:
            Game.objects.get_or_create(
                slug=slug,
                defaults={
                    'title': title,
                    'game_type': gtype,
                    'status': Game.Status.ACTIVE,
                    'is_active': True,
                    'min_entry_coins': Decimal('10.00'),
                    'max_entry_coins': Decimal('50000.00'),
                },
            )

    def _login(self, url, username, password):
        res = self.client.post(url, {'username': username, 'password': password}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.content)
        data = res.json()
        token = (
            data.get('access')
            or data.get('data', {}).get('access_token')
            or data.get('data', {}).get('tokens', {}).get('access')
        )
        self.assertTrue(token, f"No token returned from {url}: {data}")
        return token

    def test_01_auth_and_catalog_permissions(self):
        # Unauthenticated request rejected
        unauth = self.client.get('/api/v1/dragon-tiger/rooms/')
        self.assertEqual(unauth.status_code, status.HTTP_401_UNAUTHORIZED)

        # Player cannot access Admin endpoints
        p1_token = self._login('/api/user/login/', 'audit_player1', 'AuditPassword123!')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {p1_token}')
        forbidden = self.client.get('/api/admin/casino/rooms/')
        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)

        # View public games
        games_res = self.client.get('/api/v1/games/public/')
        self.assertEqual(games_res.status_code, status.HTTP_200_OK)

    @patch.object(DragonTigerSyncService, '_ensure_timer_thread', return_value=None)
    def test_02_dragon_tiger_full_flow_and_admin_control(self, _mock_timer_thread):
        p1_token = self._login('/api/user/login/', 'audit_player1', 'AuditPassword123!')
        admin_token = self._login('/api/admin/login/', 'audit_admin', 'AuditPassword123!')

        # Player views rooms & enters room
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {p1_token}')
        rooms_res = self.client.get('/api/v1/dragon-tiger/rooms/')
        self.assertEqual(rooms_res.status_code, status.HTTP_200_OK)

        enter_res = self.client.post('/api/v1/dragon-tiger/enter-room/', {}, format='json')
        self.assertEqual(enter_res.status_code, status.HTTP_200_OK)
        room_id = enter_res.json()['data']['room_id']
        round_id = enter_res.json()['data']['round_id']

        # Invalid bet rejected
        bad_bet = self.client.post(
            '/api/v1/dragon-tiger/confirm-bet/',
            {'room_id': room_id, 'round_id': round_id, 'selection': 'INVALID', 'bet_amount': 100},
            format='json',
        )
        self.assertEqual(bad_bet.status_code, status.HTTP_400_BAD_REQUEST)

        # Place & confirm valid bet
        place_res = self.client.post(
            '/api/v1/dragon-tiger/place-bet/',
            {'room_id': room_id, 'round_id': round_id, 'selection': 'DRAGON', 'bet_amount': 100},
            format='json',
        )
        self.assertEqual(place_res.status_code, status.HTTP_200_OK)

        confirm_res = self.client.post(
            '/api/v1/dragon-tiger/confirm-bet/',
            {'room_id': room_id, 'round_id': round_id, 'selection': 'DRAGON', 'bet_amount': 100},
            format='json',
        )
        self.assertEqual(confirm_res.status_code, status.HTTP_201_CREATED)

        # Player triggers Deal Now; shift the shared LiveGameRound timestamps into
        # its 10s declaration window (t = 20..30s) so Admin can declare a winner.
        deal_now_res = self.client.post(
            '/api/v1/dragon-tiger/deal-now/',
            {'room_id': room_id, 'round_id': round_id},
            format='json',
        )
        self.assertEqual(deal_now_res.status_code, status.HTTP_200_OK)

        dt_round = DragonTigerRound.objects.get(id=round_id)
        if dt_round.live_round_id:
            from apps.games.models import LiveGameRound
            now = timezone.now()
            LiveGameRound.objects.filter(pk=dt_round.live_round_id).update(
                betting_started_at=now - timedelta(seconds=25),
                betting_closes_at=now - timedelta(seconds=5),
                declaration_deadline=now + timedelta(seconds=5),
                round_ends_at=now + timedelta(seconds=5),
            )
        else:
            now = timezone.now()
            dt_round.deal_now_started_at = now - timedelta(seconds=8)
            dt_round.game_started_at = now - timedelta(seconds=6)
            dt_round.declaration_deadline = dt_round.game_started_at + timedelta(seconds=15)
            dt_round.declaration_locked = False
            dt_round.save(update_fields=[
                'deal_now_started_at', 'game_started_at',
                'declaration_deadline', 'declaration_locked',
            ])

        # Admin views room & declares DRAGON win
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {admin_token}')
        adm_room = self.client.get(f'/api/admin/casino/rooms/DRAGON_TIGER/{room_id}/')
        self.assertEqual(adm_room.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(adm_room.json()['data']['total_bet_amount'], 100.0)

        adm_decl = self.client.post(
            f'/api/admin/casino/rooms/DRAGON_TIGER/{room_id}/declare/',
            {'round_id': str(round_id), 'winning_side': 'DRAGON'},
            format='json',
        )
        self.assertEqual(adm_decl.status_code, status.HTTP_200_OK)

        # Player deals, views result, history, leaderboard, and leaves room
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {p1_token}')
        deal_res = self.client.post(
            '/api/v1/dragon-tiger/deal/',
            {'room_id': room_id, 'round_id': round_id},
            format='json',
        )
        self.assertEqual(deal_res.status_code, status.HTTP_200_OK)
        self.assertEqual(deal_res.json()['data']['result'], 'DRAGON')

        res_view = self.client.get(f'/api/v1/dragon-tiger/result/{round_id}/')
        self.assertEqual(res_view.status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get('/api/v1/dragon-tiger/history/').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get('/api/v1/dragon-tiger/leaderboard/').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.post('/api/v1/dragon-tiger/leave-room/', {'room_id': room_id}, format='json').status_code, status.HTTP_200_OK)

    def test_03_andar_bahar_full_flow(self):
        p1_token = self._login('/api/user/login/', 'audit_player1', 'AuditPassword123!')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {p1_token}')

        self.assertEqual(self.client.get('/api/v1/andhra-bhar/rooms/').status_code, status.HTTP_200_OK)
        bad_create = self.client.post('/api/v1/andhra-bhar/create/', {'selection': 'INVALID', 'betAmount': 100}, format='json')
        self.assertEqual(bad_create.status_code, status.HTTP_400_BAD_REQUEST)

        create_res = self.client.post('/api/v1/andhra-bhar/create/', {'selection': 'ANDHRA', 'betAmount': 100, 'countdown': 5}, format='json')
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        game_id = create_res.json()['gameId']

        self.assertEqual(self.client.get(f'/api/v1/andhra-bhar/{game_id}/status/').status_code, status.HTTP_200_OK)
        # Declare result via Admin override and check result endpoint
        admin_token = self._login('/api/admin/login/', 'audit_admin', 'AuditPassword123!')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {admin_token}')
        self.assertEqual(
            self.client.post('/api/admin/casino/rooms/ANDHRA_BHAR/1/declare/', {'round_id': game_id, 'winning_side': 'ANDHRA'}, format='json').status_code,
            status.HTTP_200_OK,
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {p1_token}')
        self.assertEqual(self.client.get(f'/api/v1/andhra-bhar/{game_id}/result/').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get('/api/v1/andhra-bhar/history/').status_code, status.HTTP_200_OK)

    def test_04_lucky_7_full_flow(self):
        p1_token = self._login('/api/user/login/', 'audit_player1', 'AuditPassword123!')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {p1_token}')

        self.assertEqual(self.client.get('/api/v1/lucky-7/rooms/').status_code, status.HTTP_200_OK)
        bad_bet = self.client.post('/api/v1/lucky-7/place-bet/', {'betType': 'INVALID', 'betAmount': 100}, format='json')
        self.assertEqual(bad_bet.status_code, status.HTTP_400_BAD_REQUEST)

        bet_res = self.client.post('/api/v1/lucky-7/place-bet/', {'betType': 'ABOVE_7', 'betAmount': 100}, format='json')
        self.assertEqual(bet_res.status_code, status.HTTP_201_CREATED)
        bet_id = bet_res.json()['data']['betId']

        self.assertEqual(self.client.post(f'/api/v1/lucky-7/{bet_id}/result/', {}, format='json').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get('/api/v1/lucky-7/history/').status_code, status.HTTP_200_OK)

    def test_05_teen_patti_full_flow(self):
        p1_token = self._login('/api/user/login/', 'audit_player1', 'AuditPassword123!')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {p1_token}')

        rooms_res = self.client.get('/api/v1/teenpatti/rooms/')
        self.assertEqual(rooms_res.status_code, status.HTTP_200_OK)
        room_id = rooms_res.json()['data']['rooms'][0]['id']

        join_res = self.client.post('/api/v1/teenpatti/join-room/', {'room_id': room_id}, format='json')
        self.assertEqual(join_res.status_code, status.HTTP_200_OK)

        bet_res = self.client.post('/api/v1/teenpatti/place-bet/', {'room_id': room_id, 'amount': 50}, format='json')
        self.assertEqual(bet_res.status_code, status.HTTP_201_CREATED)

        deal_res = self.client.post('/api/v1/teenpatti/deal/', {'room_id': room_id, 'allow_bots': True}, format='json')
        self.assertEqual(deal_res.status_code, status.HTTP_200_OK)
        round_id = deal_res.json()['data']['round_id']

        self.assertEqual(self.client.get(f'/api/v1/teenpatti/game-state/?round_id={round_id}').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.post('/api/v1/teenpatti/see-cards/', {'round_id': round_id}, format='json').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.post('/api/v1/teenpatti/pack/', {'round_id': round_id}, format='json').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get(f'/api/v1/teenpatti/result/?round_id={round_id}').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get('/api/v1/teenpatti/history/').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.post('/api/v1/teenpatti/leave-room/', {'room_id': room_id}, format='json').status_code, status.HTTP_200_OK)

    def test_06_rummy_and_admin_overview_flow(self):
        room = RummyRoom.objects.create(room_name='Audit Rummy Table', min_bet=Decimal('50.00'), max_bet=Decimal('5000.00'))
        p1_token = self._login('/api/user/login/', 'audit_player1', 'AuditPassword123!')
        p2_token = self._login('/api/user/login/', 'audit_player2', 'AuditPassword123!')
        admin_token = self._login('/api/admin/login/', 'audit_admin', 'AuditPassword123!')

        # Player 1 joins & leaves (tests refund)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {p1_token}')
        self.assertEqual(self.client.get('/api/v1/rummy/rooms/').status_code, status.HTTP_200_OK)
        j1 = self.client.post('/api/v1/rummy/rooms/join/', {'room_id': str(room.id), 'bet_amount': 100}, format='json')
        self.assertEqual(j1.status_code, status.HTTP_200_OK)
        leave_res = self.client.post('/api/v1/rummy/rooms/leave/', {'room_id': str(room.id)}, format='json')
        self.assertEqual(leave_res.status_code, status.HTTP_200_OK)

        # Both join, start, draw, discard, drop, check status/result/wallet
        j1 = self.client.post('/api/v1/rummy/rooms/join/', {'room_id': str(room.id), 'bet_amount': 100}, format='json')
        self.assertEqual(j1.status_code, status.HTTP_200_OK)
        game_id = j1.json()['data']['game_id']

        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {p2_token}')
        j2 = self.client.post('/api/v1/rummy/rooms/join/', {'room_id': str(room.id), 'bet_amount': 100}, format='json')
        self.assertEqual(j2.status_code, status.HTTP_200_OK)

        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {p1_token}')
        start_res = self.client.post('/api/v1/rummy/game/start/', {'game_id': game_id}, format='json')
        self.assertEqual(start_res.status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get(f'/api/v1/rummy/game/status/?game_id={game_id}').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.post('/api/v1/rummy/game/drop/', {'game_id': game_id}, format='json').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get(f'/api/v1/rummy/game/result/?game_id={game_id}').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get('/api/v1/rummy/wallet/balance/').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get('/api/v1/rummy/wallet/history/').status_code, status.HTTP_200_OK)

        # Admin views all casino rooms, rounds, and wallet transactions
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {admin_token}')
        self.assertEqual(self.client.get('/api/admin/casino/rooms/').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get('/api/admin/casino/rounds/').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get('/api/admin/casino/transactions/').status_code, status.HTTP_200_OK)
        analytics_res = self.client.get('/api/admin/casino/analytics/?period=7d')
        self.assertEqual(analytics_res.status_code, status.HTTP_200_OK)
        self.assertIn('Dragon Tiger', analytics_res.json()['data']['games'])

    def test_07_scheduled_room_time_gate(self):
        from datetime import timedelta
        from django.utils import timezone
        from zoneinfo import ZoneInfo

        admin_token = self._login('/api/admin/login/', 'audit_admin', 'AuditPassword123!')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {admin_token}')

        ist = ZoneInfo('Asia/Kolkata')
        future_dt = (timezone.now().astimezone(ist) + timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M')
        past_dt = (timezone.now().astimezone(ist) - timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%M')

        r_future = self.client.post(
            '/api/admin/rooms/',
            {'gameTitle': 'Dragon Tiger', 'dateTime': future_dt, 'minCoins': 100, 'maxCoins': 5000, 'seatingCapacity': 4},
            format='json',
        )
        self.assertEqual(r_future.status_code, status.HTTP_201_CREATED)
        future_id = r_future.json()['data']['id']

        r_past = self.client.post(
            '/api/admin/rooms/',
            {'gameTitle': 'Teen Patti', 'dateTime': past_dt, 'minCoins': 100, 'maxCoins': 5000, 'seatingCapacity': 4},
            format='json',
        )
        self.assertEqual(r_past.status_code, status.HTTP_201_CREATED)
        past_id = r_past.json()['data']['id']

        self.client.credentials()
        list_res = self.client.get('/api/rooms/scheduled/')
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)

        # Future room must NOT open (403 with scheduled time message)
        chk_future = self.client.get(f'/api/rooms/scheduled/{future_id}/open/')
        self.assertEqual(chk_future.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(chk_future.json()['data']['can_open'])

        # Past/current room MUST open (200 with can_open=True)
        chk_past = self.client.get(f'/api/rooms/scheduled/{past_id}/open/')
        self.assertEqual(chk_past.status_code, status.HTTP_200_OK)
        self.assertTrue(chk_past.json()['data']['can_open'])

