"""
End-to-end tests for Admin Room Creation -> Manager Game List & User Panel Sync,
Manager Coin Limit Updates, and Manager Game Enable/Disable Reflection in User Panel.
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.games.dragon_tiger.models import DragonTigerRoom
from apps.games.models import Game
from apps.rooms.models import GameRoom

User = get_user_model()


class ManagerGameAndRoomSyncTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username='mgr_sync_admin',
            email='mgr_sync_admin@example.com',
            phone='9200000001',
            password='Password@123',
            role='ADMIN',
            is_staff=True,
        )
        self.manager = User.objects.create_user(
            username='mgr_sync_manager',
            email='mgr_sync_manager@example.com',
            phone='9200000002',
            password='Password@123',
            role='MANAGER',
        )
        self.player = User.objects.create_user(
            username='mgr_sync_player',
            email='mgr_sync_player@example.com',
            phone='9200000003',
            password='Password@123',
            role='USER',
        )
        self.dt_game = Game.objects.create(
            title='Dragon Tiger',
            slug='dragon-tiger',
            game_type=Game.GameType.CUSTOM,
            status=Game.Status.ACTIVE,
            is_active=True,
            min_entry_coins=Decimal('10.00'),
            max_entry_coins=Decimal('50000.00'),
            min_players=2,
            max_players=100,
        )
        self.dt_room = DragonTigerRoom.objects.create(
            room_name='Standard Dragon Tiger Table',
            min_bet=Decimal('10.00'),
            max_bet=Decimal('50000.00'),
        )

    def test_admin_room_appears_in_user_and_manager_portals(self):
        self.client.force_authenticate(user=self.admin)
        create_resp = self.client.post(
            '/api/rooms/admin/matches/',
            {
                'gameTitle': 'Dragon Tiger',
                'minCoins': 100,
                'maxCoins': 5000,
            },
            format='json',
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        room_id = create_resp.data['data']['id']

        # Visible in User Panel scheduled rooms
        self.client.force_authenticate(user=self.player)
        user_rooms_resp = self.client.get('/api/rooms/scheduled/')
        self.assertEqual(user_rooms_resp.status_code, status.HTTP_200_OK)
        user_room_ids = [r['id'] for r in user_rooms_resp.data['data']['rooms']]
        self.assertIn(room_id, user_room_ids)

        # Visible in Casino Manager Game List & Rooms endpoints
        self.client.force_authenticate(user=self.manager)
        mgr_games_resp = self.client.get('/api/casino-manager/games/')
        self.assertEqual(mgr_games_resp.status_code, status.HTTP_200_OK)
        dt_entry = next(g for g in mgr_games_resp.data['data']['games'] if g['slug'] == 'dragon-tiger')
        self.assertGreaterEqual(dt_entry['rooms_count'], 1)
        self.assertIn(room_id, [r['id'] for r in dt_entry['rooms']])

        mgr_rooms_resp = self.client.get('/api/casino-manager/rooms/')
        self.assertEqual(mgr_rooms_resp.status_code, status.HTTP_200_OK)
        self.assertIn(room_id, [r['id'] for r in mgr_rooms_resp.data['data']['rooms']])

    def test_manager_coin_limits_propagate_to_rooms_and_user_panel(self):
        # Admin creates a room with initial limits 50 - 10000
        self.client.force_authenticate(user=self.admin)
        create_resp = self.client.post(
            '/api/rooms/admin/matches/',
            {'gameTitle': 'Dragon Tiger', 'minCoins': 50, 'maxCoins': 10000},
            format='json',
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        created_room_code = create_resp.data['data']['roomCode']

        # Manager sets new limits: 200 - 2000
        self.client.force_authenticate(user=self.manager)
        lim_resp = self.client.patch(
            '/api/casino-manager/games/dragon-tiger/limits/',
            {'minLimit': 200, 'maxLimit': 2000},
            format='json',
        )
        self.assertEqual(lim_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(lim_resp.data['data']['minLimit'], 200.0)
        self.assertEqual(lim_resp.data['data']['maxLimit'], 2000.0)

        # Verify GameRoom & DragonTigerRoom updated
        gr = GameRoom.objects.get(room_code=created_room_code)
        self.assertEqual(gr.min_entry_coins, Decimal('200.00'))
        self.assertEqual(gr.max_entry_coins, Decimal('2000.00'))
        self.dt_room.refresh_from_db()
        self.assertEqual(self.dt_room.min_bet, Decimal('200.00'))
        self.assertEqual(self.dt_room.max_bet, Decimal('2000.00'))

        # Verify User Panel enter-room & public games reflect new limits
        self.client.force_authenticate(user=self.player)
        enter_resp = self.client.post('/api/v1/dragon-tiger/enter-room/', {'room_id': self.dt_room.id}, format='json')
        self.assertEqual(enter_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(enter_resp.data['data']['min_bet'], 200.0)
        self.assertEqual(enter_resp.data['data']['max_bet'], 2000.0)

        pub_resp = self.client.get('/api/games/public/')
        dt_pub = next(g for g in pub_resp.data['data'] if g['slug'] == 'dragon-tiger')
        self.assertEqual(float(dt_pub['min_entry_coins']), 200.0)
        self.assertEqual(float(dt_pub['max_entry_coins']), 2000.0)

    def test_manager_disable_and_enable_game_reflects_in_user_panel(self):
        self.client.force_authenticate(user=self.admin)
        create_resp = self.client.post(
            '/api/rooms/admin/matches/',
            {'gameTitle': 'Dragon Tiger', 'minCoins': 100, 'maxCoins': 5000},
            format='json',
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        room_dto_id = create_resp.data['data']['id']

        # Unauthorized player cannot toggle
        self.client.force_authenticate(user=self.player)
        forbid = self.client.post('/api/casino-manager/games/dragon-tiger/toggle-status/', {}, format='json')
        self.assertEqual(forbid.status_code, status.HTTP_403_FORBIDDEN)

        # Manager disables Dragon Tiger
        self.client.force_authenticate(user=self.manager)
        off_resp = self.client.post('/api/casino-manager/games/dragon-tiger/toggle-status/', {}, format='json')
        self.assertEqual(off_resp.status_code, status.HTTP_200_OK)
        self.assertFalse(off_resp.data['data']['is_active'])
        self.assertEqual(off_resp.data['data']['status'], 'Inactive')

        # User Panel: hidden from public games, hidden from scheduled rooms, blocked from opening/entering
        self.client.force_authenticate(user=self.player)
        pub_resp = self.client.get('/api/games/public/')
        self.assertNotIn('dragon-tiger', [g['slug'] for g in pub_resp.data['data']])

        sched_resp = self.client.get('/api/rooms/scheduled/')
        self.assertNotIn(room_dto_id, [r['id'] for r in sched_resp.data['data']['rooms']])

        open_resp = self.client.get(f'/api/rooms/scheduled/{room_dto_id}/open/')
        self.assertEqual(open_resp.status_code, status.HTTP_403_FORBIDDEN)

        enter_resp = self.client.post('/api/v1/dragon-tiger/enter-room/', {'room_id': self.dt_room.id}, format='json')
        self.assertEqual(enter_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Manager re-enables Dragon Tiger -> reflected back in User Panel
        self.client.force_authenticate(user=self.manager)
        on_resp = self.client.post('/api/casino-manager/games/dragon-tiger/toggle-status/', {}, format='json')
        self.assertEqual(on_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(on_resp.data['data']['is_active'])

        self.client.force_authenticate(user=self.player)
        pub_resp2 = self.client.get('/api/games/public/')
        self.assertIn('dragon-tiger', [g['slug'] for g in pub_resp2.data['data']])
        sched_resp2 = self.client.get('/api/rooms/scheduled/')
        self.assertIn(room_dto_id, [r['id'] for r in sched_resp2.data['data']['rooms']])
        enter_resp2 = self.client.post('/api/v1/dragon-tiger/enter-room/', {'room_id': self.dt_room.id}, format='json')
        self.assertEqual(enter_resp2.status_code, status.HTTP_200_OK)

