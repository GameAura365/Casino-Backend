"""
Comprehensive Tests for Centralized In-App & Real-Time Notification System.
Covers:
1. Notification model creation, event classification, and read/unread state.
2. Reusable notification service and all required lifecycle event dispatchers:
   - Registration success.
   - User coin purchase request.
   - Agent purchase approval or rejection.
   - User coin selling request.
   - Agent selling approval or rejection.
   - Agent coin purchase request.
   - Admin coin allocation.
   - Game start.
   - Game win.
   - Game loss.
   - Game cancellation.
3. Notification List API with pagination and read/category filters.
4. Unread Notification Count API.
5. Mark-as-Read API for individual notifications.
6. Mark-All-as-Read API.
7. Cross-user isolation and security (notifications sent ONLY to the correct user).
8. Real-time delivery via Django Channels WebSocket consumer.
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.notifications.models import Notification
from apps.notifications.services import NotificationService

User = get_user_model()


class NotificationBaseTestCase(TestCase):
    def setUp(self):
        # Users
        self.admin = User.objects.create_user(
            username='admin_boss',
            email='admin@notify.com',
            phone='+919800000001',
            password='AdminPassword123!',
            role=User.Role.ADMIN,
            is_staff=True,
            is_superuser=True
        )
        self.agent = User.objects.create_user(
            username='agent_smith',
            email='agent@notify.com',
            phone='+919800000002',
            password='AgentPassword123!',
            role=User.Role.AGENT
        )
        self.player_1 = User.objects.create_user(
            username='player_one',
            email='p1@notify.com',
            phone='+919800000003',
            password='PlayerPassword123!',
            role=User.Role.USER
        )
        self.player_2 = User.objects.create_user(
            username='player_two',
            email='p2@notify.com',
            phone='+919800000004',
            password='PlayerPassword123!',
            role=User.Role.USER
        )

        # Clear automatic registration notifications so tests start with a clean inbox
        Notification.objects.all().delete()

        # API Clients
        self.client_admin = APIClient()
        self.client_admin.force_authenticate(user=self.admin)

        self.client_agent = APIClient()
        self.client_agent.force_authenticate(user=self.agent)

        self.client_p1 = APIClient()
        self.client_p1.force_authenticate(user=self.player_1)

        self.client_p2 = APIClient()
        self.client_p2.force_authenticate(user=self.player_2)


class NotificationModelTests(NotificationBaseTestCase):
    """Unit tests for Notification model."""

    def test_notification_creation_and_defaults(self):
        n = Notification.objects.create(
            user=self.player_1,
            title="Test Alert",
            message="Your match is ready.",
            event_type=Notification.EventType.GAME_START,
            category=Notification.Category.GAME,
            data={"match_id": 101}
        )
        self.assertEqual(n.user, self.player_1)
        self.assertFalse(n.is_read)
        self.assertIsNone(n.read_at)
        self.assertEqual(n.event_type, Notification.EventType.GAME_START)
        self.assertEqual(n.category, Notification.Category.GAME)
        self.assertEqual(n.data.get("match_id"), 101)

    def test_mark_as_read_method(self):
        n = Notification.objects.create(
            user=self.player_1,
            title="Important Alert",
            message="Check your balance."
        )
        self.assertFalse(n.is_read)
        n.mark_as_read()
        n.refresh_from_db()
        self.assertTrue(n.is_read)
        self.assertIsNotNone(n.read_at)

    def test_to_dict_serialization(self):
        n = Notification.objects.create(
            user=self.player_1,
            title="Coin Win",
            message="Won 50 coins",
            event_type=Notification.EventType.GAME_WIN
        )
        d = n.to_dict()
        self.assertEqual(d['id'], n.id)
        self.assertEqual(d['user_id'], self.player_1.id)
        self.assertEqual(d['title'], "Coin Win")
        self.assertEqual(d['event_type'], Notification.EventType.GAME_WIN)


class NotificationServiceEventTests(NotificationBaseTestCase):
    """
    Tests for all 10+ required event flows in NotificationService.
    """

    def test_registration_success_notification(self):
        # 1. Registration success event
        n = NotificationService.notify_registration_success(self.player_1)
        self.assertEqual(n.user, self.player_1)
        self.assertEqual(n.event_type, Notification.EventType.REGISTRATION_SUCCESS)
        self.assertEqual(n.category, Notification.Category.ACCOUNT)
        self.assertIn("Welcome", n.message)

    def test_user_coin_purchase_request_notifications(self):
        # 2. User coin purchase request (notifies agent and user)
        class DummyPurchaseReq:
            id = 55
            request_id = "PR-55"
            user = self.player_1
            agent = self.agent
            amount = Decimal('500.00')
            payment_mode = 'UPI'
            payment_reference = 'UPI-REF-12345'

        n_agent, n_user = NotificationService.notify_user_coin_purchase_request(DummyPurchaseReq())
        self.assertEqual(n_agent.user, self.agent)
        self.assertEqual(n_agent.event_type, Notification.EventType.USER_COIN_PURCHASE_REQUEST)
        self.assertIn("requested 500.00 coins", n_agent.message)

        self.assertEqual(n_user.user, self.player_1)
        self.assertEqual(n_user.event_type, Notification.EventType.USER_COIN_PURCHASE_REQUEST)
        self.assertIn("submitted to Agent", n_user.message)

    def test_agent_purchase_approval_and_rejection(self):
        # 3. Agent purchase approval or rejection
        class DummyPurchaseReq:
            id = 56
            request_id = "PR-56"
            user = self.player_1
            agent = self.agent
            amount = Decimal('200.00')
            agent_remarks = "Invalid screenshot"

        # Approval
        n_app = NotificationService.notify_agent_purchase_decision(DummyPurchaseReq(), approved=True, agent_user=self.agent)
        self.assertEqual(n_app.user, self.player_1)
        self.assertEqual(n_app.event_type, Notification.EventType.AGENT_PURCHASE_APPROVED)
        self.assertIn("approved", n_app.title.lower())

        # Rejection
        n_rej = NotificationService.notify_agent_purchase_decision(DummyPurchaseReq(), approved=False, agent_user=self.agent)
        self.assertEqual(n_rej.user, self.player_1)
        self.assertEqual(n_rej.event_type, Notification.EventType.AGENT_PURCHASE_REJECTED)
        self.assertIn("rejected", n_rej.title.lower())
        self.assertIn("Invalid screenshot", n_rej.message)

    def test_user_coin_selling_request_notifications(self):
        # 4. User coin selling request
        class DummySellingReq:
            id = 70
            request_id = "SR-70"
            user = self.player_1
            agent = self.agent
            amount = Decimal('150.00')

        n_agent, n_user = NotificationService.notify_user_coin_selling_request(DummySellingReq())
        self.assertEqual(n_agent.user, self.agent)
        self.assertEqual(n_agent.event_type, Notification.EventType.USER_COIN_SELLING_REQUEST)
        self.assertEqual(n_user.user, self.player_1)
        self.assertEqual(n_user.event_type, Notification.EventType.USER_COIN_SELLING_REQUEST)

    def test_agent_selling_approval_and_rejection(self):
        # 5. Agent selling approval or rejection
        class DummySellingReq:
            id = 71
            request_id = "SR-71"
            user = self.player_1
            agent = self.agent
            amount = Decimal('150.00')
            rejection_reason = "Bank account details mismatch"

        # Approval
        n_app = NotificationService.notify_agent_selling_decision(
            DummySellingReq(), approved=True, agent_user=self.agent, payment_reference="IMPS998811"
        )
        self.assertEqual(n_app.user, self.player_1)
        self.assertEqual(n_app.event_type, Notification.EventType.AGENT_SELLING_APPROVED)

        # Rejection
        n_rej = NotificationService.notify_agent_selling_decision(
            DummySellingReq(), approved=False, agent_user=self.agent, reason="Bank account details mismatch"
        )
        self.assertEqual(n_rej.user, self.player_1)
        self.assertEqual(n_rej.event_type, Notification.EventType.AGENT_SELLING_REJECTED)
        self.assertIn("unlocked", n_rej.message.lower())

    def test_agent_coin_purchase_request_notifications(self):
        # 6. Agent coin purchase request (notifies admin and agent)
        class DummyAgentCoinReq:
            id = 12
            request_id = "ACR-12"
            agent = self.agent
            amount = Decimal('10000.00')

        n_admins, n_agent = NotificationService.notify_agent_coin_purchase_request(DummyAgentCoinReq())
        self.assertGreaterEqual(len(n_admins), 1)
        self.assertEqual(n_admins[0].event_type, Notification.EventType.AGENT_COIN_PURCHASE_REQUEST)
        self.assertEqual(n_agent.user, self.agent)
        self.assertEqual(n_agent.event_type, Notification.EventType.AGENT_COIN_PURCHASE_REQUEST)

    def test_admin_coin_allocation_notification(self):
        # 7. Admin coin allocation
        n = NotificationService.notify_admin_coin_allocation(
            target_user=self.agent,
            amount=Decimal('5000.00'),
            allocated_by=self.admin,
            description="Monthly promotional quota"
        )
        self.assertEqual(n.user, self.agent)
        self.assertEqual(n.event_type, Notification.EventType.ADMIN_COIN_ALLOCATION)
        self.assertEqual(n.category, Notification.Category.WALLET)
        self.assertIn("5000.00 coins", n.message)

    def test_game_start_notification(self):
        # 8. Game start
        class DummyPart:
            def __init__(self, u, seat):
                self.user = u
                self.seat_number = seat
                self.entry_coins = Decimal('100.00')

        class DummySession:
            id = 88
            session_code = "GS-XYZ88"
            room_display_name = "Speed Ludo 1"
            participants = [DummyPart(self.player_1, 1), DummyPart(self.player_2, 2)]

        notifications = NotificationService.notify_game_start(DummySession(), participants=DummySession.participants)
        self.assertEqual(len(notifications), 2)
        self.assertEqual(notifications[0].user, self.player_1)
        self.assertEqual(notifications[0].event_type, Notification.EventType.GAME_START)
        self.assertEqual(notifications[1].user, self.player_2)
        self.assertEqual(notifications[1].event_type, Notification.EventType.GAME_START)

    def test_game_win_and_loss_notifications(self):
        # 9. Game win & 10. Game loss
        n_win = NotificationService.notify_game_win(self.player_1, Decimal('190.00'), "GS-XYZ88")
        self.assertEqual(n_win.user, self.player_1)
        self.assertEqual(n_win.event_type, Notification.EventType.GAME_WIN)
        self.assertIn("Victory", n_win.title)
        self.assertIn("190.00", n_win.message)

        n_loss = NotificationService.notify_game_loss(self.player_2, Decimal('100.00'), "GS-XYZ88")
        self.assertEqual(n_loss.user, self.player_2)
        self.assertEqual(n_loss.event_type, Notification.EventType.GAME_LOSS)
        self.assertIn("Finished", n_loss.title)

    def test_game_cancellation_notifications(self):
        # 11. Game cancellation
        class DummyPart:
            def __init__(self, u):
                self.user = u
                self.entry_coins = Decimal('100.00')

        class DummySession:
            session_code = "GS-VOID-01"
            class PartMgr:
                def select_related(self, *args):
                    return self
                def filter(self, *args, **kwargs):
                    return [DummyPart(self.player_1), DummyPart(self.player_2)]
            def __init__(self, p1, p2):
                self.player_1 = p1
                self.player_2 = p2
                self.participants = self.PartMgr()
                self.participants.player_1 = p1
                self.participants.player_2 = p2

        s = DummySession(self.player_1, self.player_2)
        notifications = NotificationService.notify_game_cancellation(s, reason="Server reboot")
        self.assertEqual(len(notifications), 2)
        for n in notifications:
            self.assertEqual(n.event_type, Notification.EventType.GAME_CANCEL)
            self.assertIn("refunded", n.message.lower())


class NotificationAPITests(NotificationBaseTestCase):
    """
    Integration tests for Notification REST APIs:
    - 3. List API with filtering and pagination.
    - 4. Unread count API.
    - 5. Mark single as read API.
    - 6. Mark all as read API.
    - 9. Correct user isolation.
    """

    def setUp(self):
        super().setUp()
        # Seed 3 notifications for player_1 (2 unread, 1 read)
        self.n1 = NotificationService.create_notification(
            user=self.player_1,
            title="First Alert",
            message="Unread message 1",
            event_type=Notification.EventType.GAME_WIN
        )
        self.n2 = NotificationService.create_notification(
            user=self.player_1,
            title="Second Alert",
            message="Unread message 2",
            event_type=Notification.EventType.USER_COIN_PURCHASE_REQUEST
        )
        self.n3 = NotificationService.create_notification(
            user=self.player_1,
            title="Third Alert",
            message="Already read message",
            event_type=Notification.EventType.REGISTRATION_SUCCESS
        )
        self.n3.mark_as_read()

        # Seed 1 notification for player_2
        self.n_p2 = NotificationService.create_notification(
            user=self.player_2,
            title="Player 2 Alert",
            message="Secret message for player 2",
            event_type=Notification.EventType.ADMIN_COIN_ALLOCATION
        )

    def test_notification_list_api(self):
        """3. GET /api/notifications/"""
        resp = self.client_p1.get('/api/notifications/')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data['success'])
        results = resp.data['data']['results']
        self.assertEqual(len(results), 3)
        self.assertEqual(resp.data['data']['unread_count'], 2)

        # Requirement 9: Verify Player 2's notification is NOT in Player 1's list
        result_ids = [item['id'] for item in results]
        self.assertNotIn(self.n_p2.id, result_ids)

    def test_notification_list_filtering(self):
        """3. GET /api/notifications/?is_read=false and ?event_type=GAME_WIN"""
        # Unread filter
        resp_unread = self.client_p1.get('/api/notifications/?is_read=false')
        self.assertEqual(resp_unread.status_code, status.HTTP_200_OK)
        results = resp_unread.data['data']['results']
        self.assertEqual(len(results), 2)
        for item in results:
            self.assertFalse(item['is_read'])

        # Event type filter
        resp_event = self.client_p1.get(f'/api/notifications/?event_type={Notification.EventType.GAME_WIN}')
        self.assertEqual(resp_event.status_code, status.HTTP_200_OK)
        results = resp_event.data['data']['results']
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['event_type'], Notification.EventType.GAME_WIN)

    def test_unread_count_api(self):
        """4. GET /api/notifications/unread-count/"""
        # Player 1 has 2 unread
        resp_p1 = self.client_p1.get('/api/notifications/unread-count/')
        self.assertEqual(resp_p1.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_p1.data['data']['unread_count'], 2)

        # Player 2 has 1 unread
        resp_p2 = self.client_p2.get('/api/notifications/unread-count/')
        self.assertEqual(resp_p2.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_p2.data['data']['unread_count'], 1)

    def test_mark_single_as_read_api(self):
        """5. POST /api/notifications/<id>/mark-read/"""
        self.assertFalse(self.n1.is_read)
        resp = self.client_p1.post(f'/api/notifications/{self.n1.id}/mark-read/')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data['success'])
        self.assertTrue(resp.data['data']['notification']['is_read'])
        self.assertEqual(resp.data['data']['unread_count'], 1)

        self.n1.refresh_from_db()
        self.assertTrue(self.n1.is_read)
        self.assertIsNotNone(self.n1.read_at)

    def test_mark_all_as_read_api(self):
        """6. POST /api/notifications/mark-all-read/"""
        self.assertEqual(NotificationService.get_unread_count(self.player_1), 2)
        resp = self.client_p1.post('/api/notifications/mark-all-read/')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data['success'])
        self.assertEqual(resp.data['data']['marked_count'], 2)
        self.assertEqual(resp.data['data']['unread_count'], 0)

        # Verify DB records updated
        self.assertEqual(NotificationService.get_unread_count(self.player_1), 0)

        # Verify Player 2's unread count was NOT affected
        self.assertEqual(NotificationService.get_unread_count(self.player_2), 1)

    def test_user_isolation_security(self):
        """
        9. Ensure notifications are sent only to the correct user.
        - Player 1 cannot mark Player 2's notification as read.
        - Player 1 cannot delete Player 2's notification.
        """
        # Player 1 attempts to mark Player 2's notification as read
        resp_mark = self.client_p1.post(f'/api/notifications/{self.n_p2.id}/mark-read/')
        self.assertEqual(resp_mark.status_code, status.HTTP_403_FORBIDDEN)

        # Verify Player 2's notification remains unread
        self.n_p2.refresh_from_db()
        self.assertFalse(self.n_p2.is_read)

        # Player 1 attempts to delete Player 2's notification
        resp_del = self.client_p1.delete(f'/api/notifications/{self.n_p2.id}/')
        self.assertEqual(resp_del.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Notification.objects.filter(id=self.n_p2.id).exists())


class RealtimeWebSocketConsumerTests(NotificationBaseTestCase):
    """
    Tests for Requirement 8 & 9: Real-time delivery and user isolation via Channels WebSockets.
    """

    async def test_websocket_rejects_unauthenticated_connection(self):
        """Unauthenticated client is closed with 4001."""
        from channels.testing import WebsocketCommunicator
        from core.asgi import application

        communicator = WebsocketCommunicator(application, "/ws/notifications/")
        connected, close_code = await communicator.connect()
        self.assertFalse(connected)
        self.assertEqual(close_code, 4001)

    async def test_websocket_authenticates_with_jwt_and_receives_live_notification(self):
        """
        Authenticated client connects via JWT, receives handshake,
        and gets live notification pushed when NotificationService creates an alert.
        """
        from channels.testing import WebsocketCommunicator
        from core.asgi import application

        token = str(AccessToken.for_user(self.player_1))
        communicator = WebsocketCommunicator(application, f"/ws/notifications/?token={token}")
        connected, _ = await communicator.connect()
        self.assertTrue(connected)

        # 1. Receive connection handshake ACK
        handshake = await communicator.receive_json_from()
        self.assertEqual(handshake['type'], "connection_established")
        self.assertEqual(handshake['user_id'], self.player_1.id)

        # 2. Trigger NotificationService.create_notification for player_1
        from channels.db import database_sync_to_async
        await database_sync_to_async(NotificationService.create_notification)(
            user=self.player_1,
            title="Realtime Coin Win",
            message="You won 250 coins in Speed Ludo!",
            event_type=Notification.EventType.GAME_WIN,
            data={"coins": "250.00"}
        )

        # 3. Verify WebSocket received live event
        event = await communicator.receive_json_from()
        self.assertEqual(event['type'], "new_notification")
        self.assertEqual(event['notification']['title'], "Realtime Coin Win")
        self.assertEqual(event['notification']['event_type'], Notification.EventType.GAME_WIN)
        self.assertEqual(event['notification']['data']['coins'], "250.00")

        # 4. Ping-Pong test
        await communicator.send_json_to({"action": "ping", "timestamp": 123456})
        pong = await communicator.receive_json_from()
        self.assertEqual(pong['type'], "pong")

        await communicator.disconnect()

    async def test_websocket_user_isolation(self):
        """
        Requirement 9: Notifications pushed to Player 1 NEVER reach Player 2's WebSocket.
        """
        from channels.testing import WebsocketCommunicator
        from core.asgi import application

        token_p2 = str(AccessToken.for_user(self.player_2))
        communicator_p2 = WebsocketCommunicator(application, f"/ws/notifications/?token={token_p2}")
        connected, _ = await communicator_p2.connect()
        self.assertTrue(connected)

        # Consume handshake for Player 2
        await communicator_p2.receive_json_from()

        # Send notification to Player 1 ONLY
        from channels.db import database_sync_to_async
        await database_sync_to_async(NotificationService.create_notification)(
            user=self.player_1,
            title="Private Player 1 Alert",
            message="Confidential payout data",
            event_type=Notification.EventType.GAME_WIN
        )

        # Check Player 2's socket - nothing should arrive
        nothing_received = await communicator_p2.receive_nothing(timeout=0.2)
        self.assertTrue(nothing_received)

        await communicator_p2.disconnect()
