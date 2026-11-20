"""
Comprehensive Tests for Game Session Management Module.
Covers:
1. Creating game sessions when rooms are ready.
2. Adding participating users.
3. Tracking entry coins for each player.
4. Maintaining game start and end times.
5. Tracking session status.
6. Handling player disconnections and reconnections.
7. Handling game cancellations with automatic refunds.
8. Maintaining game participation history.
9. Validating game completion with prize distribution and GameResult creation.
10. Supporting multiple sessions for the same room over time.
API Integration tests for all endpoints.
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.games.models import Game
from apps.rooms.models import GameRoom, RoomPlayer
from apps.rooms.services import AdminGameRoomService, UserGameRoomService
from apps.wallets.models import Wallet, WalletTransaction
from apps.wallets.services import WalletService

from .models import GameParticipant, GameResult, GameSession
from .services import GameSessionService, InvalidSessionStateException, ParticipantNotFoundException
from .settlement_service import (
    AlreadySettledException,
    CoinSettlementService,
    InvalidSettlementDataException,
)

User = get_user_model()


class GameSessionBaseTestCase(TestCase):
    def setUp(self):
        # Users
        self.admin_user = User.objects.create_user(
            username='admin_boss',
            email='admin@game.com',
            phone='+919811119901',
            password='AdminPassword123!',
            role=User.Role.ADMIN,
            is_staff=True,
            is_superuser=True
        )
        self.player_1 = User.objects.create_user(
            username='player_one',
            email='p1@game.com',
            phone='+919811119902',
            password='PlayerPassword123!',
            role=User.Role.USER
        )
        self.player_2 = User.objects.create_user(
            username='player_two',
            email='p2@game.com',
            phone='+919811119903',
            password='PlayerPassword123!',
            role=User.Role.USER
        )
        self.player_3 = User.objects.create_user(
            username='player_three',
            email='p3@game.com',
            phone='+919811119904',
            password='PlayerPassword123!',
            role=User.Role.USER
        )

        # Fund wallets
        WalletService.credit_coins(self.player_1, Decimal('5000.00'), description="Initial p1")
        WalletService.credit_coins(self.player_2, Decimal('5000.00'), description="Initial p2")
        WalletService.credit_coins(self.player_3, Decimal('5000.00'), description="Initial p3")

        # Game
        self.game = Game.objects.create(
            title="Poker Texas Pro",
            slug="poker-texas-pro",
            game_type='POKER',
            status='ACTIVE',
            is_active=True,
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('2000.00'),
            platform_fee_percent=Decimal('5.00'),
            min_players=2,
            max_players=4
        )

        # Platform GameRoom
        self.room = AdminGameRoomService.create_game_room(
            admin_user=self.admin_user,
            game=self.game,
            name="Texas Holdem Table 1",
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('1000.00'),
            entry_fee_coins=Decimal('100.00'),
            min_players=2,
            max_players=4
        )

        # API Clients
        self.client_admin = APIClient()
        self.client_admin.force_authenticate(user=self.admin_user)

        self.client_p1 = APIClient()
        self.client_p1.force_authenticate(user=self.player_1)

        self.client_p2 = APIClient()
        self.client_p2.force_authenticate(user=self.player_2)


class GameSessionServiceTests(GameSessionBaseTestCase):
    """Unit tests for GameSessionService."""

    def test_create_session_when_room_ready(self):
        """1, 2, 3, 4, 5: Create session when room has minimum players ready."""
        # Seating Player 1 and Player 2
        UserGameRoomService.join_game_room(self.player_1, self.room.id, Decimal('100.00'))
        UserGameRoomService.join_game_room(self.player_2, self.room.id, Decimal('100.00'))

        self.assertEqual(self.room.current_players_count, 2)
        self.assertTrue(self.room.can_start)

        # Create session
        session = GameSessionService.create_session_for_room(self.room.id, created_by=self.admin_user)

        self.assertIsNotNone(session.id)
        self.assertTrue(session.session_code.startswith("GS-"))
        self.assertEqual(session.status, GameSession.Status.PLAYING)
        self.assertEqual(session.session_number, 1)
        self.assertIsNotNone(session.started_at)
        self.assertIsNone(session.ended_at)
        self.assertEqual(session.total_pot, Decimal('200.00'))
        self.assertEqual(session.platform_fee_percent, Decimal('5.00'))

        # Participants check
        participants = session.participants.all()
        self.assertEqual(participants.count(), 2)

        p1_entry = participants.filter(user=self.player_1).first()
        self.assertIsNotNone(p1_entry)
        self.assertEqual(p1_entry.entry_coins, Decimal('100.00'))
        self.assertEqual(p1_entry.status, GameParticipant.Status.ACTIVE)
        self.assertEqual(p1_entry.seat_number, 1)

        p2_entry = participants.filter(user=self.player_2).first()
        self.assertIsNotNone(p2_entry)
        self.assertEqual(p2_entry.entry_coins, Decimal('100.00'))
        self.assertEqual(p2_entry.status, GameParticipant.Status.ACTIVE)
        self.assertEqual(p2_entry.seat_number, 2)

        # Room match_status updated
        self.room.refresh_from_db()
        self.assertEqual(self.room.match_status, GameRoom.MatchStatus.PLAYING)

    def test_cannot_create_session_when_min_players_not_met(self):
        """Fails to create session if fewer than min_players are seated."""
        # Only 1 player seated
        UserGameRoomService.join_game_room(self.player_1, self.room.id, Decimal('100.00'))

        with self.assertRaises(ValidationError):
            GameSessionService.create_session_for_room(self.room.id)

    def test_handle_player_disconnection_and_reconnection(self):
        """6: Handle player disconnections and reconnections."""
        UserGameRoomService.join_game_room(self.player_1, self.room.id, Decimal('100.00'))
        UserGameRoomService.join_game_room(self.player_2, self.room.id, Decimal('100.00'))
        session = GameSessionService.create_session_for_room(self.room.id)

        # Player 1 disconnects
        p1 = GameSessionService.handle_player_disconnection(session.id, self.player_1, reason="WiFi disconnected")
        self.assertEqual(p1.status, GameParticipant.Status.DISCONNECTED)
        self.assertIsNotNone(p1.disconnected_at)
        self.assertEqual(p1.disconnection_reason, "WiFi disconnected")

        # Session remains PLAYING because Player 2 is still active
        session.refresh_from_db()
        self.assertEqual(session.status, GameSession.Status.PLAYING)

        # Player 2 also disconnects -> session becomes DISRUPTED
        GameSessionService.handle_player_disconnection(session.id, self.player_2, reason="Server lag")
        session.refresh_from_db()
        self.assertEqual(session.status, GameSession.Status.DISRUPTED)

        # Player 1 reconnects -> session restored to PLAYING
        p1_reconnected = GameSessionService.handle_player_reconnection(session.id, self.player_1)
        self.assertEqual(p1_reconnected.status, GameParticipant.Status.ACTIVE)
        self.assertIsNotNone(p1_reconnected.reconnected_at)

        session.refresh_from_db()
        self.assertEqual(session.status, GameSession.Status.PLAYING)

    def test_handle_game_cancellation_and_refunds(self):
        """7: Handle game cancellations and automatic refunds."""
        UserGameRoomService.join_game_room(self.player_1, self.room.id, Decimal('200.00'))
        UserGameRoomService.join_game_room(self.player_2, self.room.id, Decimal('200.00'))
        session = GameSessionService.create_session_for_room(self.room.id)

        # Wallets have 200 locked
        w1_before = Wallet.objects.get(user=self.player_1)
        self.assertEqual(w1_before.locked_coins, Decimal('200.00'))

        # Cancel session
        cancelled_session = GameSessionService.cancel_game_session(
            session.id,
            reason="Technical maintenance abort",
            cancelled_by=self.admin_user
        )

        self.assertEqual(cancelled_session.status, GameSession.Status.CANCELLED)
        self.assertIsNotNone(cancelled_session.ended_at)
        self.assertEqual(cancelled_session.cancellation_reason, "Technical maintenance abort")

        # Both players refunded
        w1_after = Wallet.objects.get(user=self.player_1)
        self.assertEqual(w1_after.locked_coins, Decimal('0.00'))
        self.assertEqual(w1_after.available_coins, Decimal('5000.00'))

        w2_after = Wallet.objects.get(user=self.player_2)
        self.assertEqual(w2_after.locked_coins, Decimal('0.00'))
        self.assertEqual(w2_after.available_coins, Decimal('5000.00'))

        # Participants status is CANCELLED
        for p in cancelled_session.participants.all():
            self.assertEqual(p.status, GameParticipant.Status.CANCELLED)

        # Room match_status reset to WAITING
        self.room.refresh_from_db()
        self.assertEqual(self.room.match_status, GameRoom.MatchStatus.WAITING)

    def test_validate_game_completion_and_result_settlement(self):
        """9: Validate game completion, settle prize pot, and create GameResult."""
        UserGameRoomService.join_game_room(self.player_1, self.room.id, Decimal('100.00'))
        UserGameRoomService.join_game_room(self.player_2, self.room.id, Decimal('100.00'))
        session = GameSessionService.create_session_for_room(self.room.id)

        # Player 1 wins
        completed_session, result = GameSessionService.complete_game_session(
            session_identifier=session.id,
            winner_user=self.player_1,
            result_summary={"winning_hand": "Royal Flush", "winner_score": 100},
            validated_by=self.admin_user
        )

        self.assertEqual(completed_session.status, GameSession.Status.COMPLETED)
        self.assertIsNotNone(completed_session.ended_at)

        # Financial checks:
        # Pot: 200.00
        # Platform fee: 5% = 10.00
        # Net payout: 190.00
        self.assertEqual(result.winning_amount, Decimal('200.00'))
        self.assertEqual(result.platform_fee_collected, Decimal('10.00'))
        self.assertEqual(result.net_payout, Decimal('190.00'))
        self.assertTrue(result.is_validated)
        self.assertNotEqual(result.validation_hash, '')

        # Winner wallet:
        # Started with 5000. Locked 100 (4900 avail, 100 locked).
        # On win: 100 locked cleared, 190 net prize credited -> 4900 + 190 = 5090 avail, 0 locked.
        w1 = Wallet.objects.get(user=self.player_1)
        self.assertEqual(w1.available_coins, Decimal('5090.00'))
        self.assertEqual(w1.locked_coins, Decimal('0.00'))

        # Loser wallet:
        # Started with 5000. Locked 100 (4900 avail, 100 locked).
        # On loss: 100 locked forfeited -> 4900 avail, 0 locked.
        w2 = Wallet.objects.get(user=self.player_2)
        self.assertEqual(w2.available_coins, Decimal('4900.00'))
        self.assertEqual(w2.locked_coins, Decimal('0.00'))

        # Participants outcome records
        p1 = completed_session.participants.get(user=self.player_1)
        self.assertTrue(p1.is_winner)
        self.assertEqual(p1.rank, 1)
        self.assertEqual(p1.coins_won, Decimal('190.00'))
        self.assertEqual(p1.status, GameParticipant.Status.COMPLETED)

        p2 = completed_session.participants.get(user=self.player_2)
        self.assertFalse(p2.is_winner)
        self.assertEqual(p2.rank, 2)
        self.assertEqual(p2.coins_won, Decimal('0.00'))
        self.assertEqual(p2.status, GameParticipant.Status.COMPLETED)

        # Room match_status reset to WAITING for next session!
        self.room.refresh_from_db()
        self.assertEqual(self.room.match_status, GameRoom.MatchStatus.WAITING)

    def test_complete_game_fails_with_invalid_winner(self):
        """Completion validation rejects non-participating user as winner."""
        UserGameRoomService.join_game_room(self.player_1, self.room.id, Decimal('100.00'))
        UserGameRoomService.join_game_room(self.player_2, self.room.id, Decimal('100.00'))
        session = GameSessionService.create_session_for_room(self.room.id)

        # player_3 is not in session
        with self.assertRaises(ValidationError):
            GameSessionService.complete_game_session(session.id, winner_user=self.player_3)

    def test_support_multiple_sessions_for_same_room_over_time(self):
        """10: Support multiple sessions for the same room over time."""
        # --- Session 1 ---
        UserGameRoomService.join_game_room(self.player_1, self.room.id, Decimal('100.00'))
        UserGameRoomService.join_game_room(self.player_2, self.room.id, Decimal('100.00'))
        session_1 = GameSessionService.create_session_for_room(self.room.id)
        self.assertEqual(session_1.session_number, 1)

        # Complete Session 1
        GameSessionService.complete_game_session(session_1.id, winner_user=self.player_1)

        # Room is now reset to WAITING and ready for Session 2!
        self.room.refresh_from_db()
        self.assertEqual(self.room.match_status, GameRoom.MatchStatus.WAITING)

        # --- Session 2 in the same room ---
        UserGameRoomService.join_game_room(self.player_1, self.room.id, Decimal('150.00'))
        UserGameRoomService.join_game_room(self.player_3, self.room.id, Decimal('150.00'))
        session_2 = GameSessionService.create_session_for_room(self.room.id)

        self.assertEqual(session_2.session_number, 2)
        self.assertNotEqual(session_1.session_code, session_2.session_code)
        self.assertEqual(session_2.total_pot, Decimal('300.00'))

        # Verify room history has both sessions
        room_history = GameSessionService.get_room_session_history(self.room.id)
        self.assertEqual(room_history.count(), 2)
        self.assertEqual(room_history[0].session_number, 1)
        self.assertEqual(room_history[1].session_number, 2)


class GameSessionAPITests(GameSessionBaseTestCase):
    """Integration API tests for all Game Session endpoints."""

    def setUp(self):
        super().setUp()
        # Seat players in room
        UserGameRoomService.join_game_room(self.player_1, self.room.id, Decimal('100.00'))
        UserGameRoomService.join_game_room(self.player_2, self.room.id, Decimal('100.00'))

    def test_api_create_game_session(self):
        """POST /api/game-sessions/create/"""
        payload = {"room": self.room.room_code}
        response = self.client_admin.post('/api/game-sessions/create/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        data = response.data['data']
        self.assertEqual(data['status'], "PLAYING")
        self.assertEqual(data['total_pot'], "200.00")
        self.assertEqual(data['participant_count'], 2)

    def test_api_active_sessions_list(self):
        """GET /api/game-sessions/active/"""
        GameSessionService.create_session_for_room(self.room.id)
        response = self.client_p1.get('/api/game-sessions/active/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', response.data)
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0]['status'], "PLAYING")

    def test_api_session_detail(self):
        """GET /api/game-sessions/<session_code>/"""
        session = GameSessionService.create_session_for_room(self.room.id)
        response = self.client_p1.get(f'/api/game-sessions/{session.session_code}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['session_code'], session.session_code)

    def test_api_player_disconnect_and_reconnect(self):
        """POST /api/game-sessions/<code_or_id>/disconnect/ and reconnect/"""
        session = GameSessionService.create_session_for_room(self.room.id)

        # Disconnect
        resp_dc = self.client_p1.post(
            f'/api/game-sessions/{session.session_code}/disconnect/',
            {"reason": "Battery dead"},
            format='json'
        )
        self.assertEqual(resp_dc.status_code, status.HTTP_200_OK)
        self.assertTrue(resp_dc.data['success'])
        self.assertEqual(resp_dc.data['data']['status'], "DISCONNECTED")

        # Reconnect
        resp_rc = self.client_p1.post(f'/api/game-sessions/{session.session_code}/reconnect/', format='json')
        self.assertEqual(resp_rc.status_code, status.HTTP_200_OK)
        self.assertTrue(resp_rc.data['success'])
        self.assertEqual(resp_rc.data['data']['status'], "ACTIVE")

    def test_api_cancel_session(self):
        """POST /api/game-sessions/<code_or_id>/cancel/"""
        session = GameSessionService.create_session_for_room(self.room.id)
        payload = {"reason": "Tournament rescheduled"}
        response = self.client_admin.post(f'/api/game-sessions/{session.session_code}/cancel/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['status'], "CANCELLED")

    def test_api_complete_session(self):
        """POST /api/game-sessions/<code_or_id>/complete/"""
        session = GameSessionService.create_session_for_room(self.room.id)
        payload = {
            "winner_id": self.player_1.id,
            "result_summary": {"notes": "Full house beats two pair"}
        }
        response = self.client_admin.post(f'/api/game-sessions/{session.session_code}/complete/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['session']['status'], "COMPLETED")
        self.assertEqual(response.data['data']['result']['winner_username'], "player_one")
        self.assertEqual(response.data['data']['result']['net_payout'], "190.00")

    def test_api_user_session_history(self):
        """8: GET /api/game-sessions/history/"""
        session = GameSessionService.create_session_for_room(self.room.id)
        GameSessionService.complete_game_session(session.id, winner_user=self.player_1)

        response = self.client_p1.get('/api/game-sessions/history/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', response.data)
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0]['session_code'], session.session_code)
        self.assertTrue(results[0]['is_winner'])
        self.assertEqual(results[0]['coins_won'], "190.00")

    def test_api_room_session_history(self):
        """10: GET /api/game-sessions/room/<room_code>/history/"""
        # Session 1
        s1 = GameSessionService.create_session_for_room(self.room.id)
        GameSessionService.complete_game_session(s1.id, winner_user=self.player_1)

        # Session 2
        UserGameRoomService.join_game_room(self.player_1, self.room.id, Decimal('100.00'))
        UserGameRoomService.join_game_room(self.player_2, self.room.id, Decimal('100.00'))
        s2 = GameSessionService.create_session_for_room(self.room.id)
        GameSessionService.complete_game_session(s2.id, winner_user=self.player_2)

        response = self.client_admin.get(f'/api/game-sessions/room/{self.room.room_code}/history/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', response.data)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]['session_number'], 1)
        self.assertEqual(results[1]['session_number'], 2)


class CoinSettlementTestCase(GameSessionBaseTestCase):
    """
    Unit and integration tests for Game Winner & Loser Coin Settlement System:
    - Single winner net payout calculation and fee rake.
    - Loser stake debit and winner prize credit with conservation of coins.
    - Multi-player tie and split pot allocation.
    - Session cancellation and 100% locked stake refunds.
    - Non-negative wallet balance enforcement.
    - Idempotency and duplicate settlement prevention.
    - Rejection of invalid/untrusted winners.
    - Rejection/disregard of client-manipulated coin numbers.
    - API settle and settlement audit endpoints.
    """

    def setUp(self):
        super().setUp()
        # Seat 2 players in the room with 100 locked coins each
        UserGameRoomService.join_game_room(self.player_1, self.room.id, Decimal('100.00'))
        UserGameRoomService.join_game_room(self.player_2, self.room.id, Decimal('100.00'))

    def test_settle_game_single_winner(self):
        """
        Winner & Loser settlement:
        - Total pot: 200.00 (p1: 100, p2: 100)
        - Platform fee: 5% = 10.00
        - Net payout: 190.00
        - Loser (p2): locked -100, available unchanged (loss of 100)
        - Winner (p1): locked -100, available +190 (net gain +90)
        """
        session = GameSessionService.create_session_for_room(self.room.id)
        p1_wallet_before = Wallet.objects.get(user=self.player_1)
        p2_wallet_before = Wallet.objects.get(user=self.player_2)

        session, result, breakdown = CoinSettlementService.settle_game_session(
            session_identifier=session.session_code,
            outcome_type="WIN",
            winner_id=self.player_1.id,
            settled_by=self.admin_user
        )

        # Session & Result Status
        self.assertTrue(session.is_settled)
        self.assertEqual(session.status, GameSession.Status.COMPLETED)
        self.assertIsNotNone(session.settled_at)
        self.assertTrue(result.is_settled)
        self.assertEqual(result.settlement_status, GameResult.SettlementStatus.SETTLED)
        self.assertFalse(result.is_tie)
        self.assertEqual(result.winning_amount, Decimal('200.00'))
        self.assertEqual(result.platform_fee_collected, Decimal('10.00'))
        self.assertEqual(result.net_payout, Decimal('190.00'))
        self.assertTrue(len(result.validation_hash) >= 64)

        # Winner Wallet
        p1_wallet_after = Wallet.objects.get(user=self.player_1)
        self.assertEqual(p1_wallet_after.locked_coins, p1_wallet_before.locked_coins - Decimal('100.00'))
        self.assertEqual(p1_wallet_after.available_coins, p1_wallet_before.available_coins + Decimal('190.00'))
        self.assertGreaterEqual(p1_wallet_after.available_coins, Decimal('0.00'))
        self.assertGreaterEqual(p1_wallet_after.locked_coins, Decimal('0.00'))

        # Loser Wallet
        p2_wallet_after = Wallet.objects.get(user=self.player_2)
        self.assertEqual(p2_wallet_after.locked_coins, p2_wallet_before.locked_coins - Decimal('100.00'))
        self.assertEqual(p2_wallet_after.available_coins, p2_wallet_before.available_coins)
        self.assertGreaterEqual(p2_wallet_after.available_coins, Decimal('0.00'))
        self.assertGreaterEqual(p2_wallet_after.locked_coins, Decimal('0.00'))

        # Ledger Transactions
        p1_win_tx = WalletTransaction.objects.filter(
            user=self.player_1,
            category=WalletTransaction.Category.GAME_WIN,
            reference_id=session.session_code
        ).first()
        self.assertIsNotNone(p1_win_tx)
        self.assertEqual(p1_win_tx.amount, Decimal('190.00'))

        p2_loss_tx = WalletTransaction.objects.filter(
            user=self.player_2,
            category=WalletTransaction.Category.GAME_BET,
            reference_id=session.session_code
        ).first()
        self.assertIsNotNone(p2_loss_tx)
        self.assertEqual(p2_loss_tx.amount, Decimal('100.00'))

        # Room reset
        self.room.refresh_from_db()
        self.assertEqual(self.room.match_status, GameRoom.MatchStatus.WAITING)

    def test_settle_game_tie_split_pot(self):
        """
        Tie settlement with split pot:
        - 3 players: p1 (100), p2 (100), p3 (100) -> total pot 300.00
        - Platform fee: 5% = 15.00
        - Net pot: 285.00
        - Tied winners: p1 and p2 -> 285.00 / 2 = 142.50 each
        - Loser: p3 -> debited 100.00
        """
        # Add player 3 to room
        UserGameRoomService.join_game_room(self.player_3, self.room.id, Decimal('100.00'))
        session = GameSessionService.create_session_for_room(self.room.id)

        p1_avail_before = Wallet.objects.get(user=self.player_1).available_coins
        p2_avail_before = Wallet.objects.get(user=self.player_2).available_coins
        p3_avail_before = Wallet.objects.get(user=self.player_3).available_coins

        session, result, breakdown = CoinSettlementService.settle_game_session(
            session_identifier=session.session_code,
            outcome_type="TIE",
            tie_winner_ids=[self.player_1.id, self.player_2.id],
            settled_by=self.admin_user
        )

        self.assertTrue(result.is_settled)
        self.assertTrue(result.is_tie)
        self.assertEqual(result.winning_amount, Decimal('300.00'))
        self.assertEqual(result.platform_fee_collected, Decimal('15.00'))
        self.assertEqual(result.net_payout, Decimal('285.00'))

        # Participants
        part1 = session.participants.get(user=self.player_1)
        part2 = session.participants.get(user=self.player_2)
        part3 = session.participants.get(user=self.player_3)

        self.assertTrue(part1.is_winner)
        self.assertEqual(part1.rank, 1)
        self.assertEqual(part1.coins_won, Decimal('142.50'))

        self.assertTrue(part2.is_winner)
        self.assertEqual(part2.rank, 1)
        self.assertEqual(part2.coins_won, Decimal('142.50'))

        self.assertFalse(part3.is_winner)
        self.assertEqual(part3.rank, 2)
        self.assertEqual(part3.coins_won, Decimal('0.00'))

        # Wallets
        self.assertEqual(Wallet.objects.get(user=self.player_1).available_coins, p1_avail_before + Decimal('142.50'))
        self.assertEqual(Wallet.objects.get(user=self.player_2).available_coins, p2_avail_before + Decimal('142.50'))
        self.assertEqual(Wallet.objects.get(user=self.player_3).available_coins, p3_avail_before)

        # Locked coins all cleared
        self.assertEqual(Wallet.objects.get(user=self.player_1).locked_coins, Decimal('0.00'))
        self.assertEqual(Wallet.objects.get(user=self.player_2).locked_coins, Decimal('0.00'))
        self.assertEqual(Wallet.objects.get(user=self.player_3).locked_coins, Decimal('0.00'))

    def test_settle_game_cancellation_and_refund(self):
        """
        Game cancellation refund:
        - 100% of locked entry stake is returned to available balance.
        - Emits UNLOCK / REFUND transactions.
        """
        session = GameSessionService.create_session_for_room(self.room.id)
        p1_avail_before = Wallet.objects.get(user=self.player_1).available_coins
        p2_avail_before = Wallet.objects.get(user=self.player_2).available_coins

        session, result, breakdown = CoinSettlementService.settle_game_session(
            session_identifier=session.session_code,
            outcome_type="CANCELLED",
            settled_by=self.admin_user
        )

        self.assertTrue(session.is_settled)
        self.assertEqual(session.status, GameSession.Status.CANCELLED)
        self.assertEqual(result.settlement_status, GameResult.SettlementStatus.REFUNDED)
        self.assertEqual(result.net_payout, Decimal('0.00'))

        # Wallets restored
        p1_wallet = Wallet.objects.get(user=self.player_1)
        p2_wallet = Wallet.objects.get(user=self.player_2)
        self.assertEqual(p1_wallet.available_coins, p1_avail_before + Decimal('100.00'))
        self.assertEqual(p2_wallet.available_coins, p2_avail_before + Decimal('100.00'))
        self.assertEqual(p1_wallet.locked_coins, Decimal('0.00'))
        self.assertEqual(p2_wallet.locked_coins, Decimal('0.00'))

        # Refund transaction check
        refund_tx = WalletTransaction.objects.filter(
            user=self.player_1,
            category=WalletTransaction.Category.REFUND,
            reference_id=session.session_code
        ).first()
        self.assertIsNotNone(refund_tx)
        self.assertEqual(refund_tx.amount, Decimal('100.00'))

    def test_prevent_duplicate_settlement_idempotency(self):
        """
        10. Prevent duplicate settlement:
        - Calling settle again must not double credit/debit balances.
        - Raises AlreadySettledException when raise_if_settled=True.
        - Returns existing settled result when raise_if_settled=False.
        """
        session = GameSessionService.create_session_for_room(self.room.id)

        # First settlement
        session, result, _ = CoinSettlementService.settle_game_session(
            session_identifier=session.session_code,
            outcome_type="WIN",
            winner_id=self.player_1.id
        )

        p1_bal_after_first = Wallet.objects.get(user=self.player_1).available_coins

        # Second settlement attempt with raise_if_settled=True (default)
        with self.assertRaises(AlreadySettledException):
            CoinSettlementService.settle_game_session(
                session_identifier=session.session_code,
                outcome_type="WIN",
                winner_id=self.player_1.id
            )

        # Idempotent call with raise_if_settled=False
        s_idem, r_idem, _ = CoinSettlementService.settle_game_session(
            session_identifier=session.session_code,
            outcome_type="WIN",
            winner_id=self.player_1.id,
            raise_if_settled=False
        )
        self.assertEqual(s_idem.id, session.id)
        self.assertEqual(r_idem.id, result.id)

        # Verify balance remains identical (no double credit)
        self.assertEqual(Wallet.objects.get(user=self.player_1).available_coins, p1_bal_after_first)

    def test_settle_rejects_untrusted_winner_not_in_session(self):
        """
        Winner verification:
        - Declared winner must be an active session participant.
        """
        session = GameSessionService.create_session_for_room(self.room.id)

        # Attempt to award victory to player_3 who never joined this session
        with self.assertRaises(ValidationError) as ctx:
            CoinSettlementService.settle_game_session(
                session_identifier=session.session_code,
                outcome_type="WIN",
                winner_id=self.player_3.id
            )
        self.assertIn("not a participating player", str(ctx.exception))

    def test_settle_ignores_client_reported_coin_amounts(self):
        """
        Security check:
        - Frontend sending a fabricated 'client_reported_pot' of 999999.00
          is completely ignored.
        - Payout is derived exclusively from DB entry stakes (200.00).
        """
        session = GameSessionService.create_session_for_room(self.room.id)
        p1_wallet_before = Wallet.objects.get(user=self.player_1)

        payload = {
            "outcome_type": "WIN",
            "winner_id": self.player_1.id,
            "client_reported_pot": "999999.00"  # Malicious spoof attempt
        }
        response = self.client_admin.post(
            f'/api/game-sessions/{session.session_code}/settle/',
            payload,
            format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])

        # Pot should be 200.00, fee 10.00, net payout 190.00 (NOT based on 999999)
        result_data = response.data['data']['result']
        self.assertEqual(result_data['winning_amount'], "200.00")
        self.assertEqual(result_data['platform_fee_collected'], "10.00")
        self.assertEqual(result_data['net_payout'], "190.00")

        # Winner credited exact 190.00
        p1_wallet_after = Wallet.objects.get(user=self.player_1)
        self.assertEqual(p1_wallet_after.available_coins, p1_wallet_before.available_coins + Decimal('190.00'))

    def test_api_settle_endpoint_and_audit(self):
        """
        End-to-end API test:
        - POST /api/game-sessions/<session_code>/settle/ -> HTTP 200
        - POST again -> HTTP 409 Conflict (Duplicate prevention)
        - GET /api/game-sessions/<session_code>/settlement/ -> Audit trail
        """
        session = GameSessionService.create_session_for_room(self.room.id)

        # 1. Settle via API
        payload = {
            "outcome_type": "WIN",
            "winner_id": self.player_1.id,
            "engine_signature": "SIG-HMAC-SHA256-TEST-OK",
            "settlement_reference": "REF-MATCH-001",
            "round_data": {"mvp": "player_one", "duration_seconds": 120}
        }
        res1 = self.client_admin.post(
            f'/api/game-sessions/{session.session_code}/settle/',
            payload,
            format='json'
        )
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertTrue(res1.data['success'])
        self.assertEqual(res1.data['data']['result']['settlement_status'], "SETTLED")
        self.assertEqual(res1.data['data']['result']['settlement_reference'], "REF-MATCH-001")

        # 2. Duplicate settlement blocked (HTTP 409 Conflict)
        res2 = self.client_admin.post(
            f'/api/game-sessions/{session.session_code}/settle/',
            payload,
            format='json'
        )
        self.assertEqual(res2.status_code, status.HTTP_409_CONFLICT)
        self.assertFalse(res2.data['success'])
        self.assertEqual(res2.data['errors']['code'], "ALREADY_SETTLED")

        # 3. Settlement audit endpoint
        res3 = self.client_admin.get(f'/api/game-sessions/{session.session_code}/settlement/')
        self.assertEqual(res3.status_code, status.HTTP_200_OK)
        self.assertTrue(res3.data['success'])
        audit = res3.data['data']
        self.assertTrue(audit['is_settled'])
        self.assertEqual(audit['winner_username'], "player_one")
        self.assertEqual(audit['net_payout'], "190.00")
        self.assertIsNotNone(audit['validation_hash'])
        self.assertEqual(len(audit['payout_breakdown']['participants']), 2)
