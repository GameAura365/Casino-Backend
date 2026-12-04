"""
Tests for Room Management Module.
Covers room creation, stake reservations, seat allocation, game rules enforcement,
join/leave/cancel workflows, game session launching, and API permissions.
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.games.models import Game
from apps.game_sessions.models import GameSession
from apps.wallets.models import Wallet
from apps.wallets.services import InsufficientBalanceException, WalletService

from .exceptions import (
    AlreadyInRoomException,
    GameNotPlayableException,
    InvalidRoomPasswordException,
    MinPlayersNotMetException,
    NotInRoomException,
    NotRoomHostException,
    RoomFullException,
    RoomNotWaitingException,
)
from .models import (
    GameRoom,
    Room,
    RoomBotConfiguration,
    RoomParticipant,
    RoomPlayer,
    generate_unique_gameroom_code,
    generate_unique_room_code,
)
from .services import AdminGameRoomService, AdminMatchRoomService, RoomService, UserGameRoomService

User = get_user_model()


class RoomManagementBaseTestCase(TestCase):
    def setUp(self):
        # Create Users
        self.admin_user = User.objects.create_user(
            username='platform_admin',
            email='admin@platform.com',
            phone='+919811111101',
            name='Platform Admin',
            password='AdminPassword123!',
            role=User.Role.ADMIN,
            is_staff=True,
            is_superuser=True
        )
        self.agent_user = User.objects.create_user(
            username='agent_alpha',
            email='agent@platform.com',
            phone='+919811111102',
            name='Agent Alpha',
            password='AgentPassword123!',
            role=User.Role.AGENT
        )
        self.player_host = User.objects.create_user(
            username='player_host',
            email='host@platform.com',
            phone='+919811111103',
            name='Player Host',
            password='PlayerPassword123!',
            role=User.Role.USER
        )
        self.player_guest1 = User.objects.create_user(
            username='player_guest1',
            email='guest1@platform.com',
            phone='+919811111104',
            name='Player Guest 1',
            password='PlayerPassword123!',
            role=User.Role.USER
        )
        self.player_guest2 = User.objects.create_user(
            username='player_guest2',
            email='guest2@platform.com',
            phone='+919811111105',
            name='Player Guest 2',
            password='PlayerPassword123!',
            role=User.Role.USER
        )
        self.player_poor = User.objects.create_user(
            username='player_poor',
            email='poor@platform.com',
            phone='+919811111106',
            name='Player Poor',
            password='PlayerPassword123!',
            role=User.Role.USER
        )

        # Credit Wallets
        WalletService.credit_coins(self.player_host, Decimal('5000.00'), description="Initial host funds")
        WalletService.credit_coins(self.player_guest1, Decimal('3000.00'), description="Initial guest funds")
        WalletService.credit_coins(self.player_guest2, Decimal('3000.00'), description="Initial guest 2 funds")
        # player_poor has 0.00 coins

        # Create Active Game
        self.active_game = Game.objects.create(
            title="Teen Patti Royal",
            slug="teen-patti-royal",
            game_type='TEEN_PATTI',
            status='ACTIVE',
            is_active=True,
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('5000.00'),
            platform_fee_percent=Decimal('3.00'),
            min_players=2,
            max_players=6,
            supported_player_counts=[2, 4, 6]
        )

        # Inactive / Maintenance Game
        self.maintenance_game = Game.objects.create(
            title="Roulette VIP",
            slug="roulette-vip",
            game_type='ROULETTE',
            status='MAINTENANCE',
            is_active=False,
            min_entry_coins=Decimal('100.00'),
            max_entry_coins=Decimal('10000.00')
        )

        # API Clients
        self.client_host = APIClient()
        self.client_host.force_authenticate(user=self.player_host)

        self.client_guest1 = APIClient()
        self.client_guest1.force_authenticate(user=self.player_guest1)

        self.client_admin = APIClient()
        self.client_admin.force_authenticate(user=self.admin_user)

        self.client_agent = APIClient()
        self.client_agent.force_authenticate(user=self.agent_user)

        self.client_anon = APIClient()


class RoomServiceTests(RoomManagementBaseTestCase):
    def test_create_room_success(self):
        """Room is created, stake locked, and host is seated at Seat 1."""
        wallet_before = Wallet.objects.get(user=self.player_host)
        self.assertEqual(wallet_before.available_coins, Decimal('5000.00'))
        self.assertEqual(wallet_before.locked_coins, Decimal('0.00'))

        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('200.00'),
            max_players=4,
            name="Host VIP Room",
            min_players=2
        )

        self.assertIsNotNone(room.id)
        self.assertTrue(room.room_code.startswith("RM-"))
        self.assertEqual(room.status, Room.Status.WAITING)
        self.assertEqual(room.current_players_count, 1)
        self.assertEqual(room.entry_fee_coins, Decimal('200.00'))
        self.assertEqual(room.prize_pool_coins, Decimal('200.00'))
        self.assertEqual(room.created_by, self.player_host)

        # Verify host wallet coins locked
        wallet_after = Wallet.objects.get(user=self.player_host)
        self.assertEqual(wallet_after.available_coins, Decimal('4800.00'))
        self.assertEqual(wallet_after.locked_coins, Decimal('200.00'))

        # Verify host participant record
        participants = room.participants.all()
        self.assertEqual(participants.count(), 1)
        host_p = participants.first()
        self.assertEqual(host_p.user, self.player_host)
        self.assertEqual(host_p.seat_number, 1)
        self.assertTrue(host_p.is_host)
        self.assertTrue(host_p.is_ready)
        self.assertEqual(host_p.coins_locked, Decimal('200.00'))

    def test_create_room_fails_when_game_inactive(self):
        """Cannot create room for a game under maintenance or inactive."""
        with self.assertRaises(GameNotPlayableException):
            RoomService.create_room(
                user=self.player_host,
                game=self.maintenance_game,
                entry_fee_coins=Decimal('200.00')
            )

    def test_create_room_fails_when_entry_fee_out_of_bounds(self):
        """Cannot create room below min_entry_coins or above max_entry_coins."""
        with self.assertRaises(ValidationError):
            # Below min (50.00)
            RoomService.create_room(
                user=self.player_host,
                game=self.active_game,
                entry_fee_coins=Decimal('25.00')
            )

        with self.assertRaises(ValidationError):
            # Above max (5000.00)
            RoomService.create_room(
                user=self.player_host,
                game=self.active_game,
                entry_fee_coins=Decimal('6000.00')
            )

    def test_create_room_fails_when_player_counts_invalid(self):
        """Cannot create room with unsupported player counts."""
        with self.assertRaises(ValidationError):
            # max_players=5 is not in supported [2, 4, 6]
            RoomService.create_room(
                user=self.player_host,
                game=self.active_game,
                entry_fee_coins=Decimal('100.00'),
                max_players=5
            )

    def test_create_room_fails_with_insufficient_coins(self):
        """Cannot create room if host has insufficient available balance."""
        with self.assertRaises(InsufficientBalanceException):
            RoomService.create_room(
                user=self.player_poor,
                game=self.active_game,
                entry_fee_coins=Decimal('100.00')
            )

    def test_join_room_success(self):
        """Player joins room, stake locked, and gets next open seat."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00'),
            max_players=4
        )

        room, guest1_p = RoomService.join_room(
            user=self.player_guest1,
            room_identifier=room.room_code
        )

        self.assertEqual(room.current_players_count, 2)
        self.assertEqual(room.prize_pool_coins, Decimal('200.00'))
        self.assertEqual(guest1_p.seat_number, 2)
        self.assertFalse(guest1_p.is_host)
        self.assertFalse(guest1_p.is_ready)
        self.assertEqual(guest1_p.coins_locked, Decimal('100.00'))

        # Verify guest wallet
        wallet_guest = Wallet.objects.get(user=self.player_guest1)
        self.assertEqual(wallet_guest.available_coins, Decimal('2900.00'))
        self.assertEqual(wallet_guest.locked_coins, Decimal('100.00'))

    def test_join_room_rejects_already_joined_player(self):
        """Cannot join room twice."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00')
        )
        with self.assertRaises(AlreadyInRoomException):
            RoomService.join_room(user=self.player_host, room_identifier=room.id)

    def test_join_room_rejects_when_full(self):
        """Cannot join room when max_players reached."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('50.00'),
            max_players=2
        )
        RoomService.join_room(user=self.player_guest1, room_identifier=room.room_code)

        with self.assertRaises(RoomFullException):
            RoomService.join_room(user=self.player_guest2, room_identifier=room.room_code)

    def test_join_private_room_password_validation(self):
        """Private rooms require matching password/PIN."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('50.00'),
            is_private=True,
            password="SECRET_PIN_99"
        )

        # Wrong password
        with self.assertRaises(InvalidRoomPasswordException):
            RoomService.join_room(user=self.player_guest1, room_identifier=room.room_code, password="WRONG")

        # Correct password
        room, p = RoomService.join_room(user=self.player_guest1, room_identifier=room.room_code, password="SECRET_PIN_99")
        self.assertEqual(p.user, self.player_guest1)

    def test_leave_room_refunds_guest_coins(self):
        """Guest leaves room: coins unlocked, seat freed, pot decremented."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00')
        )
        RoomService.join_room(user=self.player_guest1, room_identifier=room.room_code)

        # Guest leaves
        updated_room = RoomService.leave_room(user=self.player_guest1, room_identifier=room.room_code)
        self.assertEqual(updated_room.current_players_count, 1)
        self.assertEqual(updated_room.prize_pool_coins, Decimal('100.00'))

        # Check guest wallet unlocked
        wallet_guest = Wallet.objects.get(user=self.player_guest1)
        self.assertEqual(wallet_guest.available_coins, Decimal('3000.00'))
        self.assertEqual(wallet_guest.locked_coins, Decimal('0.00'))

    def test_host_leaves_sole_player_cancels_room(self):
        """Host leaves when alone in room: room cancelled and host refunded."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00')
        )
        updated_room = RoomService.leave_room(user=self.player_host, room_identifier=room.room_code)
        self.assertEqual(updated_room.status, Room.Status.CANCELLED)
        self.assertEqual(updated_room.current_players_count, 0)
        self.assertEqual(updated_room.prize_pool_coins, Decimal('0.00'))

        wallet_host = Wallet.objects.get(user=self.player_host)
        self.assertEqual(wallet_host.available_coins, Decimal('5000.00'))
        self.assertEqual(wallet_host.locked_coins, Decimal('0.00'))

    def test_cancel_room_refunds_all_participants(self):
        """Host cancels room: all players refunded and status set to CANCELLED."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('150.00')
        )
        RoomService.join_room(user=self.player_guest1, room_identifier=room.room_code)

        cancelled_room = RoomService.cancel_room(user=self.player_host, room_identifier=room.room_code)
        self.assertEqual(cancelled_room.status, Room.Status.CANCELLED)

        # Both wallets restored
        wallet_host = Wallet.objects.get(user=self.player_host)
        self.assertEqual(wallet_host.available_coins, Decimal('5000.00'))
        self.assertEqual(wallet_host.locked_coins, Decimal('0.00'))

        wallet_guest = Wallet.objects.get(user=self.player_guest1)
        self.assertEqual(wallet_guest.available_coins, Decimal('3000.00'))
        self.assertEqual(wallet_guest.locked_coins, Decimal('0.00'))

    def test_non_host_cannot_cancel_room(self):
        """Guest cannot cancel a room hosted by another player."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00')
        )
        RoomService.join_room(user=self.player_guest1, room_identifier=room.room_code)

        with self.assertRaises(NotRoomHostException):
            RoomService.cancel_room(user=self.player_guest1, room_identifier=room.room_code)

    def test_start_game_creates_game_session(self):
        """Starting match changes status to IN_PROGRESS and launches GameSession."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00'),
            min_players=2
        )
        RoomService.join_room(user=self.player_guest1, room_identifier=room.room_code)

        started_room, session = RoomService.start_game(user=self.player_host, room_identifier=room.room_code)
        self.assertEqual(started_room.status, Room.Status.IN_PROGRESS)
        self.assertIsNotNone(started_room.started_at)
        self.assertIsInstance(session, GameSession)
        self.assertEqual(session.status, GameSession.Status.PLAYING)
        self.assertEqual(session.participants.count(), 2)

    def test_start_game_fails_when_min_players_not_met(self):
        """Cannot start game with fewer than min_players."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00'),
            min_players=2
        )
        # Only host is in room
        with self.assertRaises(MinPlayersNotMetException):
            RoomService.start_game(user=self.player_host, room_identifier=room.room_code)


class RoomAPITests(RoomManagementBaseTestCase):
    def test_api_create_room(self):
        """POST /api/rooms/ creates room and locks entry coins."""
        payload = {
            "game": self.active_game.id,
            "name": "High Stakes Lounge",
            "entry_fee_coins": "250.00",
            "max_players": 4,
            "min_players": 2,
            "is_private": False
        }
        response = self.client_host.post('/api/rooms/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        data = response.data['data']
        self.assertTrue(data['room_code'].startswith("RM-"))
        self.assertEqual(data['entry_fee_coins'], "250.00")
        self.assertEqual(data['prize_pool_coins'], "250.00")
        self.assertEqual(data['current_players_count'], 1)
        self.assertTrue(data['is_current_user_host'])
        self.assertEqual(data['current_user_seat'], 1)

    def test_api_list_lobby_rooms(self):
        """GET /api/rooms/ lists active rooms in the lobby."""
        RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00'),
            name="Open Table A"
        )
        response = self.client_guest1.get('/api/rooms/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', response.data)
        self.assertGreaterEqual(len(results), 1)

    def test_api_get_room_detail_by_code(self):
        """GET /api/rooms/<room_code>/ retrieves full table details."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00'),
            name="Inspect Table"
        )
        response = self.client_host.get(f'/api/rooms/{room.room_code}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['room_code'], room.room_code)

    def test_api_join_room(self):
        """POST /api/rooms/<room_code>/join/ joins room."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00')
        )
        response = self.client_guest1.post(f'/api/rooms/{room.room_code}/join/', {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['current_players_count'], 2)

    def test_api_toggle_ready(self):
        """POST /api/rooms/<room_code>/ready/ toggles player readiness."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00')
        )
        RoomService.join_room(user=self.player_guest1, room_identifier=room.room_code)

        response = self.client_guest1.post(f'/api/rooms/{room.room_code}/ready/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertTrue(response.data['data']['is_ready'])

    def test_api_leave_room(self):
        """POST /api/rooms/<room_code>/leave/ allows player to exit."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00')
        )
        RoomService.join_room(user=self.player_guest1, room_identifier=room.room_code)

        response = self.client_guest1.post(f'/api/rooms/{room.room_code}/leave/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['current_players_count'], 1)

    def test_api_cancel_room(self):
        """POST /api/rooms/<room_code>/cancel/ cancels waiting room."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00')
        )
        response = self.client_host.post(f'/api/rooms/{room.room_code}/cancel/', {"reason": "Changing plans"}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['status'], Room.Status.CANCELLED)

    def test_api_start_match(self):
        """POST /api/rooms/<room_code>/start/ starts the game match."""
        room = RoomService.create_room(
            user=self.player_host,
            game=self.active_game,
            entry_fee_coins=Decimal('100.00'),
            min_players=2
        )
        RoomService.join_room(user=self.player_guest1, room_identifier=room.room_code)

        response = self.client_host.post(f'/api/rooms/{room.room_code}/start/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertIn("session_id", response.data['data'])
        self.assertEqual(response.data['data']['room']['status'], Room.Status.IN_PROGRESS)

    def test_unauthenticated_requests_blocked(self):
        """Anonymous requests to room APIs return 401 Unauthorized."""
        response = self.client_anon.get('/api/rooms/')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

        response = self.client_anon.post('/api/rooms/', {"entry_fee_coins": 100}, format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


# ============================================================================
# Admin Room Management Tests (Models, Services & Validations)
# ============================================================================

class AdminRoomManagementServiceTests(RoomManagementBaseTestCase):
    """
    Tests for Admin Room Management Service Layer and business validations:
    1. Create multiple rooms for each game
    2. Set room name
    3. Select game
    4. Set max player capacity
    5. Configure bot count
    6. Set min entry coins
    7. Set max entry coins
    8. Activate/deactivate rooms
    9. Update room configurations
    10. View players currently in rooms
    """

    def test_admin_can_create_multiple_rooms_for_game(self):
        """1. Admin can create multiple distinct rooms for the same game."""
        room1 = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Teen Patti Bronze",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('500.00'),
            entry_fee_coins=Decimal('50.00'),
            max_players=4,
            bot_config={'bot_count': 2, 'is_bot_allowed': True}
        )

        room2 = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Teen Patti Silver",
            min_entry_coins=Decimal('100.00'),
            max_entry_coins=Decimal('1000.00'),
            entry_fee_coins=Decimal('100.00'),
            max_players=6,
            bot_config={'bot_count': 3, 'is_bot_allowed': True}
        )

        self.assertIsNotNone(room1.id)
        self.assertIsNotNone(room2.id)
        self.assertNotEqual(room1.id, room2.id)
        self.assertEqual(room1.game, self.active_game)
        self.assertEqual(room2.game, self.active_game)
        self.assertEqual(room1.bot_config.bot_count, 2)
        self.assertEqual(room2.bot_config.bot_count, 3)

        # Verify query count
        rooms_for_game = AdminGameRoomService.list_game_rooms({'game': self.active_game.id})
        self.assertEqual(rooms_for_game.count(), 2)

    def test_duplicate_room_name_rejected_for_same_game(self):
        """Duplicate room creation rules: Same name for the same game is rejected."""
        AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Delhi High Stakes",
            min_entry_coins=Decimal('100.00'),
            max_entry_coins=Decimal('1000.00')
        )

        with self.assertRaises(ValidationError) as ctx:
            AdminGameRoomService.create_game_room(
                admin_user=self.admin_user,
                game=self.active_game,
                name="Delhi High Stakes",  # Duplicate!
                min_entry_coins=Decimal('100.00'),
                max_entry_coins=Decimal('1000.00')
            )
        self.assertIn("already exists", str(ctx.exception))

    def test_duplicate_name_allowed_for_different_game(self):
        """Same room name under a different game is permitted."""
        other_game = Game.objects.create(
            title="Poker Legends",
            slug="poker-legends",
            game_type='POKER',
            status='ACTIVE',
            is_active=True,
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('5000.00'),
            min_players=2,
            max_players=6
        )

        r1 = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="VIP Lounge",
            min_entry_coins=Decimal('100.00'),
            max_entry_coins=Decimal('1000.00')
        )

        r2 = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=other_game,
            name="VIP Lounge",  # Same name, different game
            min_entry_coins=Decimal('100.00'),
            max_entry_coins=Decimal('1000.00')
        )
        self.assertIsNotNone(r1.id)
        self.assertIsNotNone(r2.id)

    def test_entry_coins_validation(self):
        """Minimum and maximum coin values validations."""
        # 1. min_entry <= 0
        with self.assertRaises(ValidationError):
            AdminGameRoomService.create_game_room(
                admin_user=self.admin_user,
                game=self.active_game,
                name="Negative Room",
                min_entry_coins=Decimal('0.00'),
                max_entry_coins=Decimal('500.00')
            )

        # 2. max_entry < min_entry
        with self.assertRaises(ValidationError):
            AdminGameRoomService.create_game_room(
                admin_user=self.admin_user,
                game=self.active_game,
                name="Inverted Room",
                min_entry_coins=Decimal('500.00'),
                max_entry_coins=Decimal('100.00')
            )

        # 3. min_entry < game.min_entry_coins (floor: 50.00)
        with self.assertRaises(ValidationError):
            AdminGameRoomService.create_game_room(
                admin_user=self.admin_user,
                game=self.active_game,
                name="Below Floor",
                min_entry_coins=Decimal('20.00'),
                max_entry_coins=Decimal('500.00')
            )

        # 4. max_entry > game.max_entry_coins (ceiling: 5000.00)
        with self.assertRaises(ValidationError):
            AdminGameRoomService.create_game_room(
                admin_user=self.admin_user,
                game=self.active_game,
                name="Above Ceiling",
                min_entry_coins=Decimal('100.00'),
                max_entry_coins=Decimal('99999.00')
            )

    def test_bot_count_and_capacity_validation(self):
        """Bot count and player capacity validation."""
        # bot_count >= max_players is invalid (must leave at least 1 human seat)
        with self.assertRaises(ValidationError):
            AdminGameRoomService.create_game_room(
                admin_user=self.admin_user,
                game=self.active_game,
                name="All Bots Table",
                min_entry_coins=Decimal('50.00'),
                max_entry_coins=Decimal('500.00'),
                max_players=4,
                bot_config={'bot_count': 4}  # 4 bots on 4 player table!
            )

        # Negative bot count is invalid
        with self.assertRaises(ValidationError):
            AdminGameRoomService.create_game_room(
                admin_user=self.admin_user,
                game=self.active_game,
                name="Negative Bots",
                min_entry_coins=Decimal('50.00'),
                max_entry_coins=Decimal('500.00'),
                max_players=4,
                bot_config={'bot_count': -1}
            )

    def test_active_room_status_validation_against_inactive_game(self):
        """Active room status: Cannot create or activate room for maintenance game."""
        with self.assertRaises(ValidationError):
            AdminGameRoomService.create_game_room(
                admin_user=self.admin_user,
                game=self.maintenance_game,
                name="Maintenance Table",
                min_entry_coins=Decimal('100.00'),
                max_entry_coins=Decimal('1000.00'),
                is_active=True,
                status='ACTIVE'
            )

    def test_activate_and_deactivate_rooms(self):
        """8. Activate or deactivate rooms."""
        room = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Toggle Room",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('500.00'),
            is_active=True
        )
        self.assertTrue(room.is_active)
        self.assertEqual(room.status, GameRoom.Status.ACTIVE)

        # Deactivate
        deactivated = AdminGameRoomService.toggle_game_room_status(
            admin_user=self.admin_user,
            room_identifier=room.id,
            is_active=False
        )
        self.assertFalse(deactivated.is_active)
        self.assertEqual(deactivated.status, GameRoom.Status.INACTIVE)

        # Reactivate
        activated = AdminGameRoomService.toggle_game_room_status(
            admin_user=self.admin_user,
            room_identifier=room.id,
            status='ACTIVE'
        )
        self.assertTrue(activated.is_active)
        self.assertEqual(activated.status, GameRoom.Status.ACTIVE)

    def test_update_room_configurations(self):
        """9. Update room configurations (name, limits, bots)."""
        room = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Original Room",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('500.00'),
            max_players=4,
            bot_config={'bot_count': 1}
        )

        updated = AdminGameRoomService.update_game_room(
            admin_user=self.admin_user,
            room_identifier=room.id,
            name="Renamed Room VIP",
            min_entry_coins=Decimal('100.00'),
            max_entry_coins=Decimal('2000.00'),
            max_players=6,
            bot_config={'bot_count': 3, 'bot_difficulty': 'HARD'}
        )

        self.assertEqual(updated.name, "Renamed Room VIP")
        self.assertEqual(updated.min_entry_coins, Decimal('100.00'))
        self.assertEqual(updated.max_entry_coins, Decimal('2000.00'))
        self.assertEqual(updated.max_players, 6)
        self.assertEqual(updated.bot_config.bot_count, 3)
        self.assertEqual(updated.bot_config.bot_difficulty, 'HARD')

    def test_view_players_currently_in_rooms(self):
        """10. View players currently in rooms (human players and bots)."""
        room = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Seated Players Test Table",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('500.00'),
            max_players=4
        )

        # Seat 1: Human Player
        AdminGameRoomService.add_player_to_room(
            room_identifier=room.id,
            user=self.player_host,
            coins_locked=Decimal('100.00')
        )

        # Seat 2: Automated Bot
        AdminGameRoomService.add_player_to_room(
            room_identifier=room.id,
            is_bot=True,
            bot_name="Bot-Alpha",
            coins_locked=Decimal('100.00')
        )

        players = AdminGameRoomService.get_room_players(room.id)
        self.assertEqual(players.count(), 2)
        self.assertEqual(room.current_players_count, 2)
        self.assertEqual(room.current_human_count, 1)
        self.assertEqual(room.current_bot_count, 1)
        self.assertEqual(room.available_seats, 2)

        # Seat 1 is human
        p1 = players[0]
        self.assertEqual(p1.seat_number, 1)
        self.assertFalse(p1.is_bot)
        self.assertEqual(p1.user, self.player_host)

        # Seat 2 is bot
        p2 = players[1]
        self.assertEqual(p2.seat_number, 2)
        self.assertTrue(p2.is_bot)
        self.assertEqual(p2.display_name, "Bot-Alpha")


# ============================================================================
# Admin Room Management API Tests
# ============================================================================

class AdminRoomManagementAPITests(RoomManagementBaseTestCase):
    """
    Integration tests for Admin Room Management API endpoints:
    - POST /api/rooms/admin/
    - GET /api/rooms/admin/
    - GET /api/rooms/admin/<id>/
    - PATCH /api/rooms/admin/<id>/
    - POST /api/rooms/admin/<id>/toggle-status/
    - GET /api/rooms/admin/<id>/players/
    - Role restrictions & error validations
    """

    def test_admin_create_game_room_api(self):
        """Admin creates a new GameRoom with bot configuration via API."""
        payload = {
            "game": self.active_game.id,
            "name": "Admin Created Table 1",
            "description": "High roller official room",
            "min_entry_coins": "100.00",
            "max_entry_coins": "2500.00",
            "entry_fee_coins": "100.00",
            "min_players": 2,
            "max_players": 4,
            "is_active": True,
            "status": "ACTIVE",
            "bot_config": {
                "bot_count": 2,
                "is_bot_allowed": True,
                "bot_difficulty": "HARD",
                "bot_join_delay_seconds": 3
            }
        }
        response = self.client_admin.post('/api/rooms/admin/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        data = response.data['data']
        self.assertEqual(data['name'], "Admin Created Table 1")
        self.assertEqual(data['min_entry_coins'], "100.00")
        self.assertEqual(data['bot_config']['bot_count'], 2)
        self.assertEqual(data['bot_config']['bot_difficulty'], "HARD")

    def test_admin_list_game_rooms_api(self):
        """Admin views all game rooms with filters and pagination."""
        AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Catalog Room Alpha",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('500.00')
        )
        response = self.client_admin.get('/api/rooms/admin/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', response.data)
        self.assertGreaterEqual(len(results), 1)

    def test_admin_select_game_room_api(self):
        """Admin selects specific game room to view full details."""
        room = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Inspect Admin Table",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('500.00')
        )
        response = self.client_admin.get(f'/api/rooms/admin/{room.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['name'], "Inspect Admin Table")

    def test_admin_update_game_room_api(self):
        """Admin updates room configurations via PATCH API."""
        room = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Before Patch",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('500.00'),
            max_players=4
        )
        patch_payload = {
            "name": "After Patch VIP",
            "max_entry_coins": "1000.00",
            "bot_config": {
                "bot_count": 2
            }
        }
        response = self.client_admin.patch(f'/api/rooms/admin/{room.id}/', patch_payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['name'], "After Patch VIP")
        self.assertEqual(response.data['data']['max_entry_coins'], "1000.00")
        self.assertEqual(response.data['data']['bot_config']['bot_count'], 2)

    def test_admin_toggle_room_status_api(self):
        """Admin activates and deactivates rooms via toggle-status API."""
        room = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Toggle API Table",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('500.00'),
            is_active=True
        )
        response = self.client_admin.post(f'/api/rooms/admin/{room.id}/toggle-status/', {"status": "INACTIVE"}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertFalse(response.data['data']['is_active'])
        self.assertEqual(response.data['data']['status'], "INACTIVE")

    def test_admin_view_seated_players_api(self):
        """Admin views players currently seated in rooms."""
        room = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Live Seats Table",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('500.00')
        )
        AdminGameRoomService.add_player_to_room(room.id, user=self.player_host)

        response = self.client_admin.get(f'/api/rooms/admin/{room.id}/players/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        players_data = response.data['data']['players']
        self.assertEqual(len(players_data), 1)
        self.assertEqual(players_data[0]['seat_number'], 1)

    def test_duplicate_room_creation_api_rejected(self):
        """API rejects duplicate room names for the same game (400 Bad Request)."""
        AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Duplicate API Table",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('500.00')
        )
        payload = {
            "game": self.active_game.id,
            "name": "Duplicate API Table",  # Duplicate!
            "min_entry_coins": "50.00",
            "max_entry_coins": "500.00"
        }
        response = self.client_admin.post('/api/rooms/admin/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(response.data['success'])

    def test_bot_count_exceeding_capacity_api_rejected(self):
        """API rejects bot count >= max_players (400 Bad Request)."""
        payload = {
            "game": self.active_game.id,
            "name": "Bad Bot Capacity",
            "min_entry_coins": "50.00",
            "max_entry_coins": "500.00",
            "max_players": 4,
            "bot_config": {
                "bot_count": 4  # >= 4 capacity!
            }
        }
        response = self.client_admin.post('/api/rooms/admin/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(response.data['success'])

    def test_agent_and_player_blocked_from_admin_apis(self):
        """Agents and Players attempting to use admin room APIs are blocked with 403 Forbidden."""
        # Agent blocked
        resp_agent = self.client_agent.get('/api/rooms/admin/')
        self.assertEqual(resp_agent.status_code, status.HTTP_403_FORBIDDEN)

        # Player blocked
        resp_player = self.client_host.post('/api/rooms/admin/', {
            "game": self.active_game.id,
            "name": "Hacker Room",
            "min_entry_coins": "50.00",
            "max_entry_coins": "500.00"
        }, format='json')
        self.assertEqual(resp_player.status_code, status.HTTP_403_FORBIDDEN)


# ============================================================================
# User Game Room Module Service Tests
# ============================================================================

class UserGameRoomServiceTests(RoomManagementBaseTestCase):
    """
    Unit tests for UserGameRoomService covering all 12 business flow steps & safety constraints:
    1. User views available games
    2. User selects a game
    3. Backend returns available rooms
    4. User selects a room
    5. User enters coins to play
    6. Backend validates available wallet balance
    7. Backend checks room capacity (prevents overbooking)
    8. Backend locks entry coins
    9. Backend creates room participation record
    10. User can leave before game starts
    11. On leaving, eligible locked coins are released
    12. When game starts, participation becomes active
    + Prevent duplicate room joining
    + Maintain complete room history
    """

    def setUp(self):
        super().setUp()
        # Create standard platform GameRoom
        self.standard_room = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Teen Patti Casual 1",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('1000.00'),
            entry_fee_coins=Decimal('50.00'),
            min_players=2,
            max_players=4
        )

    def test_user_views_available_games(self):
        """1. User views available games with active room counts."""
        games = UserGameRoomService.get_available_games()
        self.assertEqual(games.count(), 1)
        game_item = games.first()
        self.assertEqual(game_item.slug, "teen-patti-royal")
        self.assertEqual(game_item.active_rooms_count, 1)

    def test_backend_returns_available_rooms_for_game(self):
        """2 & 3. User selects game -> Backend returns available joinable rooms."""
        rooms = UserGameRoomService.get_available_rooms_for_game(self.active_game.slug)
        self.assertEqual(rooms.count(), 1)
        room_item = rooms.first()
        self.assertEqual(room_item.name, "Teen Patti Casual 1")
        self.assertEqual(room_item.available_seats, 4)

    def test_user_join_game_room_success(self):
        """4-9. User selects room, enters coins, locks stake, and creates RoomPlayer record."""
        wallet_before = Wallet.objects.get(user=self.player_host)
        self.assertEqual(wallet_before.available_coins, Decimal('5000.00'))
        self.assertEqual(wallet_before.locked_coins, Decimal('0.00'))

        room, player = UserGameRoomService.join_game_room(
            user=self.player_host,
            room_identifier=self.standard_room.id,
            entry_coins=Decimal('150.00')
        )

        self.assertIsNotNone(player.id)
        self.assertEqual(player.seat_number, 1)
        self.assertEqual(player.status, RoomPlayer.Status.WAITING)
        self.assertEqual(player.coins_locked, Decimal('150.00'))

        # Verify wallet balance
        wallet_after = Wallet.objects.get(user=self.player_host)
        self.assertEqual(wallet_after.available_coins, Decimal('4850.00'))
        self.assertEqual(wallet_after.locked_coins, Decimal('150.00'))

        # Room occupancy
        self.assertEqual(room.current_players_count, 1)
        self.assertEqual(room.available_seats, 3)

    def test_prevent_duplicate_room_joining(self):
        """Safety Constraint: Prevent duplicate room joining."""
        UserGameRoomService.join_game_room(
            user=self.player_host,
            room_identifier=self.standard_room.id,
            entry_coins=Decimal('100.00')
        )

        # Attempt to join again with same user
        with self.assertRaises(AlreadyInRoomException):
            UserGameRoomService.join_game_room(
                user=self.player_host,
                room_identifier=self.standard_room.id,
                entry_coins=Decimal('100.00')
            )

    def test_prevent_overbooking(self):
        """Safety Constraint: Prevent overbooking when capacity is reached."""
        small_room = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Heads-Up Duels",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('500.00'),
            min_players=2,
            max_players=2
        )

        # Player 1 joins
        UserGameRoomService.join_game_room(self.player_host, small_room.id, Decimal('100.00'))
        # Player 2 joins
        UserGameRoomService.join_game_room(self.player_guest1, small_room.id, Decimal('100.00'))

        # Room is now full (2/2)
        self.assertTrue(small_room.is_full)

        # Player 3 attempts to join -> overbooking prevented!
        with self.assertRaises(RoomFullException):
            UserGameRoomService.join_game_room(self.player_guest2, small_room.id, Decimal('100.00'))

    def test_insufficient_wallet_balance_rejected(self):
        """6. Backend validates available wallet balance and rejects insufficient coins."""
        with self.assertRaises(InsufficientBalanceException):
            UserGameRoomService.join_game_room(
                user=self.player_poor,
                room_identifier=self.standard_room.id,
                entry_coins=Decimal('50.00')
            )

    def test_entry_coins_out_of_bounds_rejected(self):
        """Validation: Coins below min or above max are rejected."""
        # Below min (50.00)
        with self.assertRaises(ValidationError):
            UserGameRoomService.join_game_room(self.player_host, self.standard_room.id, Decimal('20.00'))

        # Above max (1000.00)
        with self.assertRaises(ValidationError):
            UserGameRoomService.join_game_room(self.player_host, self.standard_room.id, Decimal('1500.00'))

    def test_user_leave_room_releases_locked_coins(self):
        """10 & 11. User leaves before game starts -> locked coins refunded, seat freed."""
        UserGameRoomService.join_game_room(
            user=self.player_host,
            room_identifier=self.standard_room.id,
            entry_coins=Decimal('200.00')
        )
        wallet_mid = Wallet.objects.get(user=self.player_host)
        self.assertEqual(wallet_mid.available_coins, Decimal('4800.00'))
        self.assertEqual(wallet_mid.locked_coins, Decimal('200.00'))

        # User leaves room
        room, player = UserGameRoomService.leave_game_room(self.player_host, self.standard_room.id)

        self.assertEqual(player.status, RoomPlayer.Status.LEFT)
        self.assertIsNotNone(player.left_at)
        self.assertEqual(player.coins_refunded, Decimal('200.00'))
        self.assertEqual(player.coins_locked, Decimal('0.00'))

        # Wallet coins fully restored
        wallet_restored = Wallet.objects.get(user=self.player_host)
        self.assertEqual(wallet_restored.available_coins, Decimal('5000.00'))
        self.assertEqual(wallet_restored.locked_coins, Decimal('0.00'))

        # Seat is freed up
        self.assertEqual(room.current_players_count, 0)
        self.assertEqual(room.available_seats, 4)

    def test_cannot_leave_after_game_starts(self):
        """Cannot leave room after match has started."""
        UserGameRoomService.join_game_room(self.player_host, self.standard_room.id, Decimal('100.00'))
        UserGameRoomService.join_game_room(self.player_guest1, self.standard_room.id, Decimal('100.00'))

        # Start match
        UserGameRoomService.start_game(self.admin_user, self.standard_room.id)

        # Attempt to leave
        with self.assertRaises(ValidationError):
            UserGameRoomService.leave_game_room(self.player_host, self.standard_room.id)

    def test_game_start_transitions_participation_to_active(self):
        """12. When the game starts, participation becomes active."""
        UserGameRoomService.join_game_room(self.player_host, self.standard_room.id, Decimal('100.00'))
        UserGameRoomService.join_game_room(self.player_guest1, self.standard_room.id, Decimal('100.00'))

        room, seated = UserGameRoomService.start_game(self.admin_user, self.standard_room.id)
        self.assertEqual(room.match_status, GameRoom.MatchStatus.PLAYING)
        self.assertIsNotNone(room.started_at)
        self.assertEqual(len(seated), 2)

        for p in seated:
            p.refresh_from_db()
            self.assertEqual(p.status, RoomPlayer.Status.ACTIVE)

    def test_maintain_complete_room_history(self):
        """Maintain complete room history across joins and exits."""
        # Join and leave
        UserGameRoomService.join_game_room(self.player_host, self.standard_room.id, Decimal('100.00'))
        UserGameRoomService.leave_game_room(self.player_host, self.standard_room.id)

        # Join again
        UserGameRoomService.join_game_room(self.player_host, self.standard_room.id, Decimal('200.00'))

        history = UserGameRoomService.get_user_room_history(self.player_host)
        self.assertEqual(history.count(), 2)

        left_record = history.filter(status=RoomPlayer.Status.LEFT).first()
        self.assertIsNotNone(left_record)
        self.assertEqual(left_record.coins_refunded, Decimal('100.00'))

        active_record = history.filter(status=RoomPlayer.Status.WAITING).first()
        self.assertIsNotNone(active_record)
        self.assertEqual(active_record.coins_locked, Decimal('200.00'))


# ============================================================================
# User Game Room Module API Tests
# ============================================================================

class UserGameRoomAPITests(RoomManagementBaseTestCase):
    """
    Integration tests for User Game Room APIs:
    - GET /api/rooms/user/games/
    - GET /api/rooms/user/games/<game>/rooms/
    - GET /api/rooms/user/rooms/<room>/
    - POST /api/rooms/user/rooms/<room>/join/
    - POST /api/rooms/user/rooms/<room>/leave/
    - POST /api/rooms/user/rooms/<room>/start/
    - GET /api/rooms/user/history/
    - GET /api/rooms/user/active/
    """

    def setUp(self):
        super().setUp()
        self.game_room = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.active_game,
            name="Live User Flow Room",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('500.00'),
            entry_fee_coins=Decimal('100.00'),
            min_players=2,
            max_players=4
        )

    def test_api_view_available_games(self):
        """1. GET /api/rooms/user/games/"""
        response = self.client_host.get('/api/rooms/user/games/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', response.data)
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0]['slug'], "teen-patti-royal")
        self.assertEqual(results[0]['active_rooms_count'], 1)

    def test_api_view_available_rooms_for_game(self):
        """2 & 3. GET /api/rooms/user/games/<game>/rooms/"""
        response = self.client_host.get(f'/api/rooms/user/games/{self.active_game.slug}/rooms/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', response.data)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['name'], "Live User Flow Room")
        self.assertEqual(results[0]['available_seats'], 4)

    def test_api_select_room_details(self):
        """4. GET /api/rooms/user/rooms/<room>/"""
        response = self.client_host.get(f'/api/rooms/user/rooms/{self.game_room.room_code}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        data = response.data['data']
        self.assertEqual(data['room_code'], self.game_room.room_code)
        self.assertFalse(data['is_user_joined'])
        self.assertEqual(data['available_seats'], 4)

    def test_api_user_join_room_locks_coins(self):
        """5-9. POST /api/rooms/user/rooms/<room>/join/"""
        payload = {"entry_coins": "150.00"}
        response = self.client_host.post(f'/api/rooms/user/rooms/{self.game_room.room_code}/join/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        part = response.data['data']['participation']
        self.assertEqual(part['seat_number'], 1)
        self.assertEqual(part['status'], "WAITING")
        self.assertEqual(part['coins_locked'], "150.00")

        # Check wallet
        wallet = Wallet.objects.get(user=self.player_host)
        self.assertEqual(wallet.available_coins, Decimal('4850.00'))
        self.assertEqual(wallet.locked_coins, Decimal('150.00'))

    def test_api_duplicate_join_rejected(self):
        """Safety: Duplicate room joining is rejected with 400 Bad Request."""
        payload = {"entry_coins": "100.00"}
        self.client_host.post(f'/api/rooms/user/rooms/{self.game_room.room_code}/join/', payload, format='json')

        response = self.client_host.post(f'/api/rooms/user/rooms/{self.game_room.room_code}/join/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(response.data['success'])

    def test_api_user_leave_room_refunds_coins(self):
        """10 & 11. POST /api/rooms/user/rooms/<room>/leave/"""
        # First join
        self.client_host.post(f'/api/rooms/user/rooms/{self.game_room.room_code}/join/', {"entry_coins": "200.00"}, format='json')

        # Now leave
        response = self.client_host.post(f'/api/rooms/user/rooms/{self.game_room.room_code}/leave/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['coins_refunded'], "200.00")

        # Coins unlocked in wallet
        wallet = Wallet.objects.get(user=self.player_host)
        self.assertEqual(wallet.available_coins, Decimal('5000.00'))
        self.assertEqual(wallet.locked_coins, Decimal('0.00'))

    def test_api_user_room_history(self):
        """GET /api/rooms/user/history/"""
        self.client_host.post(f'/api/rooms/user/rooms/{self.game_room.room_code}/join/', {"entry_coins": "100.00"}, format='json')
        self.client_host.post(f'/api/rooms/user/rooms/{self.game_room.room_code}/leave/')

        response = self.client_host.get('/api/rooms/user/history/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', response.data)
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0]['status'], "LEFT")
        self.assertEqual(results[0]['coins_refunded'], "100.00")

    def test_api_user_current_active_room(self):
        """GET /api/rooms/user/active/"""
        # Not seated
        resp1 = self.client_host.get('/api/rooms/user/active/')
        self.assertIsNone(resp1.data['data']['active_room'])

        # Seated
        self.client_host.post(f'/api/rooms/user/rooms/{self.game_room.room_code}/join/', {"entry_coins": "100.00"}, format='json')
        resp2 = self.client_host.get('/api/rooms/user/active/')
        self.assertIsNotNone(resp2.data['data']['active_room'])
        self.assertEqual(resp2.data['data']['active_room']['seat_number'], 1)
        self.assertEqual(resp2.data['data']['active_room']['status'], "WAITING")


class ScheduledRoomTimeGateTests(RoomManagementBaseTestCase):
    """
    Admin-created rooms must only open at/after their scheduled time.
    These tests cover schedule validation, the public open-check API, and the
    backend join/start gates that protect against direct API calls.
    """

    def _schedule_label(self, hours=2):
        from datetime import timedelta
        from django.utils import timezone
        from zoneinfo import ZoneInfo

        return (timezone.now().astimezone(ZoneInfo('Asia/Kolkata')) + timedelta(hours=hours)).strftime(
            '%Y-%m-%dT%H:%M'
        )

    def _create_future_room(self):
        return AdminMatchRoomService.create_match(
            admin_user=self.admin_user,
            data={
                'gameTitle': self.active_game.slug,
                'dateTime': self._schedule_label(),
                'minCoins': 50,
                'maxCoins': 1000,
                'seatingCapacity': 4,
            }
        )

    def test_admin_created_future_room_is_closed(self):
        room = self._create_future_room()
        is_open, scheduled_dt, message = AdminMatchRoomService.check_room_open_time(room)
        self.assertFalse(is_open)
        self.assertIsNotNone(scheduled_dt)
        self.assertIn('will open at', message)

    def test_admin_schedule_is_normalized_to_ist(self):
        room = self._create_future_room()
        self.assertTrue(room.custom_rules['date_time'].endswith('+05:30'))

    def test_admin_create_room_rejects_invalid_schedule(self):
        with self.assertRaises(ValueError):
            AdminMatchRoomService.create_match(
                admin_user=self.admin_user,
                data={
                    'gameTitle': self.active_game.slug,
                    'dateTime': 'not-a-real-date',
                    'minCoins': 50,
                    'maxCoins': 1000,
                }
            )

    def test_public_open_check_returns_open_time(self):
        room = self._create_future_room()
        response = self.client_anon.get(f'/api/rooms/scheduled/room-{room.id}/open/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(response.data['data']['can_open'])
        self.assertIn('will open at', response.data['message'])
        self.assertIn('opensAtDisplay', response.data['data']['room'])

    def test_user_cannot_join_future_scheduled_room(self):
        room = self._create_future_room()
        with self.assertRaises(RoomNotWaitingException) as ctx:
            UserGameRoomService.join_game_room(
                user=self.player_host,
                room_identifier=room.id,
                entry_coins=Decimal('100.00')
            )
        self.assertIn('will open at', str(ctx.exception))

    def test_room_cannot_start_before_scheduled_time(self):
        room = self._create_future_room()
        RoomPlayer.objects.create(
            room=room,
            user=self.player_host,
            seat_number=1,
            is_bot=False,
            status=RoomPlayer.Status.WAITING,
            coins_locked=Decimal('100.00')
        )
        RoomPlayer.objects.create(
            room=room,
            user=self.player_guest1,
            seat_number=2,
            is_bot=False,
            status=RoomPlayer.Status.WAITING,
            coins_locked=Decimal('100.00')
        )

        with self.assertRaises(RoomNotWaitingException) as ctx:
            UserGameRoomService.start_game(self.admin_user, room.id)
        self.assertIn('will open at', str(ctx.exception))


