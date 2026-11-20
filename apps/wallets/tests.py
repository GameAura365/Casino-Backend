import uuid
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import UserProfile
from apps.agents.models import AgentProfile
from apps.notifications.models import Notification
from apps.wallets.models import Wallet, WalletTransaction, CoinPurchaseRequest, CoinSellingRequest
from apps.wallets.services import (
    WalletService,
    UserCoinPurchaseService,
    UserCoinSellingService,
    InsufficientBalanceException,
    WalletFrozenException,
)

User = get_user_model()


class WalletModelAndSignalTests(TestCase):
    """
    Unit tests for Wallet model, signals, constraints, and balance properties.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            username="player1",
            email="player1@test.com",
            phone="+919876543210",
            name="Player One",
            password="StrongPassword123!",
            role=User.Role.USER
        )

    def test_wallet_automatically_created_on_user_creation(self):
        """Requirement 1: Automatically create wallets when accounts are created."""
        self.assertTrue(hasattr(self.user, 'wallet'))
        self.assertIsNotNone(self.user.wallet)
        self.assertEqual(self.user.wallet.available_coins, Decimal('0.00'))
        self.assertEqual(self.user.wallet.locked_coins, Decimal('0.00'))
        self.assertEqual(self.user.wallet.total_balance, Decimal('0.00'))
        self.assertFalse(self.user.wallet.is_locked)

    def test_total_balance_calculation(self):
        """Verifies total_balance combines available and locked coins."""
        wallet = self.user.wallet
        wallet.available_coins = Decimal('150.50')
        wallet.locked_coins = Decimal('49.50')
        wallet.save(update_fields=['available_coins', 'locked_coins'])
        self.assertEqual(wallet.total_balance, Decimal('200.00'))

    def test_check_constraint_prevents_negative_available_coins(self):
        """Requirement 8: Prevent negative balances via DB check constraint."""
        wallet = self.user.wallet
        wallet.available_coins = Decimal('-10.00')
        with self.assertRaises((IntegrityError, ValidationError)):
            wallet.save()

    def test_check_constraint_prevents_negative_locked_coins(self):
        """Requirement 8: Prevent negative locked coins via DB check constraint."""
        wallet = self.user.wallet
        wallet.locked_coins = Decimal('-5.00')
        with self.assertRaises((IntegrityError, ValidationError)):
            wallet.save()


class WalletServiceTests(TestCase):
    """
    Unit tests for WalletService layer business logic, concurrency guards,
    and ledger audit trail.
    """

    def setUp(self):
        self.admin_user = User.objects.create_user(
            username="admin1",
            email="admin1@test.com",
            phone="+919800000001",
            name="Admin User",
            password="AdminPassword123!",
            role=User.Role.ADMIN
        )
        self.agent_user = User.objects.create_user(
            username="agent1",
            email="agent1@test.com",
            phone="+919800000002",
            name="Agent User",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        self.player_user = User.objects.create_user(
            username="player2",
            email="player2@test.com",
            phone="+919800000003",
            name="Player Two",
            password="PlayerPassword123!",
            role=User.Role.USER
        )

    def test_credit_coins_success_and_ledger_entry(self):
        """Requirement 3 & 9: Credit coins and record auditable ledger entry."""
        wallet, tx = WalletService.credit_coins(
            user=self.player_user,
            amount=Decimal('500.00'),
            category=WalletTransaction.Category.DEPOSIT,
            description="User online coin top-up",
            reference_id="PAY_REF_1001",
            performed_by=self.admin_user
        )

        self.assertEqual(wallet.available_coins, Decimal('500.00'))
        self.assertEqual(wallet.locked_coins, Decimal('0.00'))
        self.assertEqual(wallet.total_balance, Decimal('500.00'))

        # Check ledger entry
        self.assertEqual(tx.wallet, wallet)
        self.assertEqual(tx.user, self.player_user)
        self.assertEqual(tx.transaction_type, WalletTransaction.TransactionType.CREDIT)
        self.assertEqual(tx.category, WalletTransaction.Category.DEPOSIT)
        self.assertEqual(tx.amount, Decimal('500.00'))
        self.assertEqual(tx.available_balance_before, Decimal('0.00'))
        self.assertEqual(tx.available_balance_after, Decimal('500.00'))
        self.assertEqual(tx.locked_balance_before, Decimal('0.00'))
        self.assertEqual(tx.locked_balance_after, Decimal('0.00'))
        self.assertEqual(tx.reference_id, "PAY_REF_1001")
        self.assertEqual(tx.performed_by, self.admin_user)

    def test_credit_coins_rejects_negative_or_zero_amount(self):
        with self.assertRaises(ValidationError):
            WalletService.credit_coins(self.player_user, Decimal('0.00'))

        with self.assertRaises(ValidationError):
            WalletService.credit_coins(self.player_user, Decimal('-50.00'))

    def test_credit_coins_blocked_when_wallet_frozen(self):
        wallet = self.player_user.wallet
        wallet.is_locked = True
        wallet.save(update_fields=['is_locked'])

        with self.assertRaises(WalletFrozenException):
            WalletService.credit_coins(self.player_user, Decimal('100.00'))

    def test_debit_coins_success_and_ledger_entry(self):
        """Requirement 4 & 9: Debit coins and verify ledger history."""
        # Setup initial coins
        WalletService.credit_coins(self.player_user, Decimal('300.00'))

        wallet, tx = WalletService.debit_coins(
            user=self.player_user,
            amount=Decimal('100.00'),
            category=WalletTransaction.Category.WITHDRAWAL,
            description="User withdrawal request"
        )

        self.assertEqual(wallet.available_coins, Decimal('200.00'))
        self.assertEqual(tx.transaction_type, WalletTransaction.TransactionType.DEBIT)
        self.assertEqual(tx.available_balance_before, Decimal('300.00'))
        self.assertEqual(tx.available_balance_after, Decimal('200.00'))

    def test_debit_coins_validates_insufficient_balance(self):
        """Requirement 7 & 8: Validate insufficient balance and prevent negative balance."""
        WalletService.credit_coins(self.player_user, Decimal('50.00'))

        with self.assertRaises(InsufficientBalanceException):
            WalletService.debit_coins(self.player_user, Decimal('100.00'))

        # Ensure balance did not mutate
        self.player_user.wallet.refresh_from_db()
        self.assertEqual(self.player_user.wallet.available_coins, Decimal('50.00'))

    def test_lock_and_unlock_coins_flow(self):
        """Requirement 5 & 6: Lock coins into game and unlock back upon cancellation."""
        WalletService.credit_coins(self.player_user, Decimal('200.00'))

        # 1. Lock coins for match entry
        wallet, lock_tx = WalletService.lock_coins(
            user=self.player_user,
            amount=Decimal('80.00'),
            category=WalletTransaction.Category.GAME_BET,
            description="Entry stake for Match #99"
        )

        self.assertEqual(wallet.available_coins, Decimal('120.00'))
        self.assertEqual(wallet.locked_coins, Decimal('80.00'))
        self.assertEqual(wallet.total_balance, Decimal('200.00'))
        self.assertEqual(lock_tx.transaction_type, WalletTransaction.TransactionType.LOCK)
        self.assertEqual(lock_tx.locked_balance_after, Decimal('80.00'))

        # 2. Insufficient available coins to lock more
        with self.assertRaises(InsufficientBalanceException):
            WalletService.lock_coins(self.player_user, Decimal('150.00'))

        # 3. Unlock coins (game refunded)
        wallet, unlock_tx = WalletService.unlock_coins(
            user=self.player_user,
            amount=Decimal('80.00'),
            category=WalletTransaction.Category.REFUND,
            description="Match #99 cancelled refund"
        )

        self.assertEqual(wallet.available_coins, Decimal('200.00'))
        self.assertEqual(wallet.locked_coins, Decimal('0.00'))
        self.assertEqual(wallet.total_balance, Decimal('200.00'))
        self.assertEqual(unlock_tx.transaction_type, WalletTransaction.TransactionType.UNLOCK)

    def test_unlock_coins_validates_insufficient_locked_amount(self):
        WalletService.credit_coins(self.player_user, Decimal('100.00'))
        WalletService.lock_coins(self.player_user, Decimal('30.00'))

        with self.assertRaises(InsufficientBalanceException):
            # Attempt to unlock 50 when only 30 is locked
            WalletService.unlock_coins(self.player_user, Decimal('50.00'))

    def test_transfer_coins_between_agent_and_user(self):
        """Atomic transfer between two wallets with two balanced ledger entries."""
        WalletService.credit_coins(self.agent_user, Decimal('1000.00'))

        agent_w, player_w, s_tx, r_tx = WalletService.transfer_coins(
            sender=self.agent_user,
            receiver=self.player_user,
            amount=Decimal('250.00'),
            description="Agent coin distribution"
        )

        self.assertEqual(agent_w.available_coins, Decimal('750.00'))
        self.assertEqual(player_w.available_coins, Decimal('250.00'))

        self.assertEqual(s_tx.transaction_type, WalletTransaction.TransactionType.DEBIT)
        self.assertEqual(s_tx.amount, Decimal('250.00'))
        self.assertEqual(s_tx.available_balance_after, Decimal('750.00'))

        self.assertEqual(r_tx.transaction_type, WalletTransaction.TransactionType.CREDIT)
        self.assertEqual(r_tx.amount, Decimal('250.00'))
        self.assertEqual(r_tx.available_balance_after, Decimal('250.00'))

    def test_transfer_coins_rejects_self_transfer(self):
        WalletService.credit_coins(self.agent_user, Decimal('500.00'))
        with self.assertRaises(ValidationError):
            WalletService.transfer_coins(self.agent_user, self.agent_user, Decimal('100.00'))


class WalletAPITests(APITestCase):
    """
    Integration tests for DRF Wallet Endpoints, Permissions, and JSON Envelopes.
    """

    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin_api",
            email="admin_api@test.com",
            phone="+919700000001",
            name="Admin API",
            password="AdminPassword123!",
            role=User.Role.ADMIN
        )
        self.agent = User.objects.create_user(
            username="agent_api",
            email="agent_api@test.com",
            phone="+919700000002",
            name="Agent API",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        AgentProfile.objects.get_or_create(user=self.agent, defaults={'agent_code': 'AG_API_01'})

        self.player = User.objects.create_user(
            username="player_api",
            email="player_api@test.com",
            phone="+919700000003",
            name="Player API",
            password="PlayerPassword123!",
            role=User.Role.USER
        )
        profile, _ = UserProfile.objects.get_or_create(user=self.player)
        profile.agent = self.agent
        profile.save(update_fields=['agent'])
        self.player.refresh_from_db()

        # Fund Agent
        WalletService.credit_coins(self.agent, Decimal('1000.00'))

    def test_get_own_wallet_balance_api(self):
        """GET /api/wallets/balance/"""
        self.client.force_authenticate(user=self.agent)
        url = reverse('wallets:wallet-balance')
        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['available_coins'], '1000.00')
        self.assertEqual(response.data['data']['locked_coins'], '0.00')
        self.assertEqual(response.data['data']['total_balance'], '1000.00')

    def test_admin_views_user_wallet_balance_api(self):
        """GET /api/wallets/users/<id>/balance/"""
        self.client.force_authenticate(user=self.admin)
        url = reverse('wallets:user-wallet-balance-admin', kwargs={'user_id': self.player.id})
        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['owner_username'], 'player_api')

    def test_credit_coins_api_by_admin(self):
        """POST /api/wallets/credit/"""
        self.client.force_authenticate(user=self.admin)
        url = reverse('wallets:wallet-credit')
        payload = {
            "user_id": self.player.id,
            "amount": "150.00",
            "category": "DEPOSIT",
            "description": "Admin test deposit",
            "reference_id": "TEST_REF_001"
        }
        response = self.client.post(url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['wallet']['available_coins'], '150.00')
        self.assertEqual(response.data['data']['transaction']['amount'], '150.00')

    def test_debit_coins_api_insufficient_balance(self):
        """POST /api/wallets/debit/ with insufficient balance returns HTTP 400."""
        self.client.force_authenticate(user=self.player)
        url = reverse('wallets:wallet-debit')
        payload = {
            "amount": "999.00",
            "category": "WITHDRAWAL"
        }
        response = self.client.post(url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(response.data['success'])
        self.assertIn("Insufficient available balance", str(response.data['errors']))

    def test_lock_and_unlock_coins_api(self):
        """POST /api/wallets/lock/ and POST /api/wallets/unlock/"""
        # First credit player
        WalletService.credit_coins(self.player, Decimal('200.00'))

        self.client.force_authenticate(user=self.player)

        # 1. Lock 50 coins
        lock_url = reverse('wallets:wallet-lock')
        lock_resp = self.client.post(lock_url, {"amount": "50.00", "category": "GAME_BET"}, format='json')
        self.assertEqual(lock_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(lock_resp.data['data']['wallet']['available_coins'], '150.00')
        self.assertEqual(lock_resp.data['data']['wallet']['locked_coins'], '50.00')

        # 2. Unlock 50 coins
        unlock_url = reverse('wallets:wallet-unlock')
        unlock_resp = self.client.post(unlock_url, {"amount": "50.00", "category": "REFUND"}, format='json')
        self.assertEqual(unlock_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(unlock_resp.data['data']['wallet']['available_coins'], '200.00')
        self.assertEqual(unlock_resp.data['data']['wallet']['locked_coins'], '0.00')

    def test_transfer_coins_api(self):
        """POST /api/wallets/transfer/"""
        self.client.force_authenticate(user=self.agent)
        url = reverse('wallets:wallet-transfer')
        payload = {
            "receiver_identifier": self.player.username,
            "amount": "300.00",
            "description": "Agent player distribution"
        }
        response = self.client.post(url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['sender_balance']['available_coins'], '700.00')

        # Check player balance
        self.player.wallet.refresh_from_db()
        self.assertEqual(self.player.wallet.available_coins, Decimal('300.00'))

    def test_wallet_transaction_history_api(self):
        """GET /api/wallets/transactions/"""
        # Execute some transactions for player
        WalletService.credit_coins(self.player, Decimal('100.00'), category=WalletTransaction.Category.DEPOSIT)
        WalletService.lock_coins(self.player, Decimal('20.00'), category=WalletTransaction.Category.GAME_BET)

        self.client.force_authenticate(user=self.player)
        url = reverse('wallets:wallet-transactions-history')
        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['count'], 2)
        self.assertEqual(len(response.data['data']['results']), 2)


# ============================================================================
# User Coin Purchase Service & API Tests (Player -> Agent Business Flow)
# ============================================================================

class UserCoinPurchaseServiceTests(TestCase):
    """
    Unit tests for UserCoinPurchaseService:
    1. Player selects assigned agent & submits coin purchase request.
    2. Agent & player receive in-app notifications.
    3. Concurrency-safe approval with agent wallet check, balance deduction & player credit.
    4. Duplicate approval strictly prevented.
    5. Insufficient agent balance prevents approval.
    6. Agent rejects request: no coins transferred, rejection reason stored, player notified.
    7. Cross-agent isolation: Agent B cannot process Agent A's user request.
    """

    def setUp(self):
        # 1. Create Agent Alpha
        self.agent_alpha = User.objects.create_user(
            username="agent_alpha",
            email="alpha@agent.com",
            phone="+919811110001",
            name="Agent Alpha",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        AgentProfile.objects.get_or_create(user=self.agent_alpha, defaults={'agent_code': 'AG_ALPHA'})
        # Fund Agent Alpha with 1,000 coins
        WalletService.credit_coins(self.agent_alpha, Decimal('1000.00'))
        self.agent_alpha.wallet.refresh_from_db()

        # 2. Create Agent Beta
        self.agent_beta = User.objects.create_user(
            username="agent_beta",
            email="beta@agent.com",
            phone="+919811110002",
            name="Agent Beta",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        AgentProfile.objects.get_or_create(user=self.agent_beta, defaults={'agent_code': 'AG_BETA'})
        WalletService.credit_coins(self.agent_beta, Decimal('500.00'))
        self.agent_beta.wallet.refresh_from_db()

        # 3. Create Player (Assigned to Agent Alpha)
        self.player = User.objects.create_user(
            username="player_tom",
            email="tom@player.com",
            phone="+919811110003",
            name="Player Tom",
            password="PlayerPassword123!",
            role=User.Role.USER
        )
        profile, _ = UserProfile.objects.get_or_create(user=self.player)
        profile.agent = self.agent_alpha
        profile.save(update_fields=['agent'])
        self.player.refresh_from_db()

    def test_submit_purchase_request_and_agent_notified(self):
        """
        Business flow 1, 2, 3, 4:
        Player submits request -> Status PENDING -> Agent receives in-app alert.
        """
        payload = {
            "amount": Decimal('250.00'),
            "payment_mode": "UPI",
            "payment_reference": "UPI/UTR/891823901",
            "user_notes": "Paid via GooglePay"
        }

        coin_req = UserCoinPurchaseService.submit_purchase_request(self.player, payload)

        self.assertIsNotNone(coin_req.id)
        self.assertTrue(coin_req.request_id.startswith("UPR-"))
        self.assertEqual(coin_req.user, self.player)
        self.assertEqual(coin_req.agent, self.agent_alpha)
        self.assertEqual(coin_req.amount, Decimal('250.00'))
        self.assertEqual(coin_req.status, CoinPurchaseRequest.Status.PENDING)
        self.assertEqual(coin_req.payment_reference, "UPI/UTR/891823901")

        # 4. Agent receives in-app notification
        agent_notifs = Notification.objects.filter(user=self.agent_alpha)
        self.assertTrue(agent_notifs.exists())
        self.assertIn("New User Coin Purchase Request", agent_notifs.first().title)
        self.assertIn(coin_req.request_id, agent_notifs.first().message)

        # Player receives submission confirmation
        player_notifs = Notification.objects.filter(user=self.player)
        self.assertTrue(player_notifs.exists())
        self.assertIn("Submitted", player_notifs.first().title)

    def test_approve_purchase_request_transfers_coins_and_creates_ledgers(self):
        """
        Business flow 7, 8, 9, 10:
        Agent approves request -> Coins deducted from agent & credited to player ->
        Two ledger entries -> Player receives approval notification.
        """
        coin_req = UserCoinPurchaseService.submit_purchase_request(
            self.player,
            {"amount": Decimal('300.00'), "payment_reference": "UTR-1002"}
        )

        agent_initial_balance = self.agent_alpha.wallet.available_coins
        player_initial_balance = self.player.wallet.available_coins

        # Agent Alpha approves
        approved_req, s_tx, r_tx = UserCoinPurchaseService.approve_purchase_request(
            request_id=coin_req.id,
            agent_user=self.agent_alpha,
            agent_remarks="Payment verified in UPI bank statement"
        )

        self.assertEqual(approved_req.status, CoinPurchaseRequest.Status.APPROVED)
        self.assertEqual(approved_req.agent_remarks, "Payment verified in UPI bank statement")
        self.assertIsNotNone(approved_req.verified_at)

        # Verify wallet balances
        self.agent_alpha.wallet.refresh_from_db()
        self.player.wallet.refresh_from_db()
        self.assertEqual(self.agent_alpha.wallet.available_coins, agent_initial_balance - Decimal('300.00'))
        self.assertEqual(self.player.wallet.available_coins, player_initial_balance + Decimal('300.00'))

        # Verify double-entry ledger
        self.assertEqual(s_tx.transaction_type, WalletTransaction.TransactionType.DEBIT)
        self.assertEqual(s_tx.amount, Decimal('300.00'))
        self.assertEqual(s_tx.reference_id, approved_req.request_id)

        self.assertEqual(r_tx.transaction_type, WalletTransaction.TransactionType.CREDIT)
        self.assertEqual(r_tx.amount, Decimal('300.00'))
        self.assertEqual(r_tx.reference_id, approved_req.request_id)

        # 9. Player notification
        approval_notif = Notification.objects.filter(user=self.player, title__icontains="Approved").first()
        self.assertIsNotNone(approval_notif)
        self.assertIn("credited to your wallet", approval_notif.message)

    def test_insufficient_agent_balance_prevents_approval(self):
        """Requirement: Check agent wallet balance before allowing approval."""
        # Request 5,000 coins while agent only has 1,000
        coin_req = UserCoinPurchaseService.submit_purchase_request(
            self.player,
            {"amount": Decimal('5000.00')}
        )

        with self.assertRaises(InsufficientBalanceException):
            UserCoinPurchaseService.approve_purchase_request(coin_req.id, self.agent_alpha)

        # Balances must remain unchanged
        self.agent_alpha.wallet.refresh_from_db()
        self.player.wallet.refresh_from_db()
        self.assertEqual(self.agent_alpha.wallet.available_coins, Decimal('1000.00'))
        self.assertEqual(self.player.wallet.available_coins, Decimal('0.00'))

    def test_prevent_duplicate_approvals(self):
        """Requirement: Prevent duplicate approvals with row-level locks."""
        coin_req = UserCoinPurchaseService.submit_purchase_request(
            self.player,
            {"amount": Decimal('200.00')}
        )

        # First approval succeeds
        UserCoinPurchaseService.approve_purchase_request(coin_req.id, self.agent_alpha)

        # Second approval attempt MUST raise ValidationError
        with self.assertRaises(ValidationError) as ctx:
            UserCoinPurchaseService.approve_purchase_request(coin_req.id, self.agent_alpha)

        self.assertIn("cannot be approved because it has already been processed", str(ctx.exception))

    def test_agent_rejects_request_records_reason_no_coins_transferred(self):
        """
        Business flow 7, 9:
        Agent rejects request -> Status REJECTED -> Reason recorded -> No coins moved.
        """
        coin_req = UserCoinPurchaseService.submit_purchase_request(
            self.player,
            {"amount": Decimal('400.00'), "payment_reference": "FAKE-UTR-99"}
        )

        agent_initial = self.agent_alpha.wallet.available_coins
        player_initial = self.player.wallet.available_coins

        rejected_req = UserCoinPurchaseService.reject_purchase_request(
            request_id=coin_req.id,
            agent_user=self.agent_alpha,
            agent_remarks="UTR reference not found in bank statement"
        )

        self.assertEqual(rejected_req.status, CoinPurchaseRequest.Status.REJECTED)
        self.assertEqual(rejected_req.agent_remarks, "UTR reference not found in bank statement")

        # Balances untouched
        self.agent_alpha.wallet.refresh_from_db()
        self.player.wallet.refresh_from_db()
        self.assertEqual(self.agent_alpha.wallet.available_coins, agent_initial)
        self.assertEqual(self.player.wallet.available_coins, player_initial)

        # Verify rejection notification sent to player
        notif = Notification.objects.filter(user=self.player, title__icontains="Rejected").first()
        self.assertIsNotNone(notif)
        self.assertIn("UTR reference not found", notif.message)

    def test_cross_agent_isolation_blocks_agent_beta(self):
        """Requirement: Ensure an agent can only process requests from their assigned users."""
        coin_req = UserCoinPurchaseService.submit_purchase_request(
            self.player,
            {"amount": Decimal('100.00')}
        )

        # Agent Beta attempts to approve Agent Alpha's player request -> MUST fail with PermissionDenied
        with self.assertRaises(PermissionDenied):
            UserCoinPurchaseService.approve_purchase_request(coin_req.id, self.agent_beta)

        # Agent Beta attempts to reject -> MUST fail with PermissionDenied
        with self.assertRaises(PermissionDenied):
            UserCoinPurchaseService.reject_purchase_request(coin_req.id, self.agent_beta)


class UserCoinPurchaseAPITests(APITestCase):
    """
    Integration tests for DRF Endpoints:
    - POST /api/wallets/purchase-requests/ (Player submits)
    - GET /api/wallets/purchase-requests/?status=PENDING (Agent lists)
    - POST /api/wallets/purchase-requests/<id>/approve/ (Agent approves)
    - POST /api/wallets/purchase-requests/<id>/reject/ (Agent rejects)
    """

    def setUp(self):
        self.agent = User.objects.create_user(
            username="agent_api",
            email="agent_api@test.com",
            phone="+919870000001",
            name="Agent API",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        AgentProfile.objects.get_or_create(user=self.agent, defaults={'agent_code': 'AG_API_1'})
        WalletService.credit_coins(self.agent, Decimal('1500.00'))

        self.other_agent = User.objects.create_user(
            username="agent_other",
            email="agent_other@test.com",
            phone="+919870000002",
            name="Agent Other",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        AgentProfile.objects.get_or_create(user=self.other_agent, defaults={'agent_code': 'AG_OTHER'})

        self.player = User.objects.create_user(
            username="player_api",
            email="player_api@test.com",
            phone="+919870000003",
            name="Player API",
            password="PlayerPassword123!",
            role=User.Role.USER
        )
        profile, _ = UserProfile.objects.get_or_create(user=self.player)
        profile.agent = self.agent
        profile.save(update_fields=['agent'])
        self.player.refresh_from_db()

    def test_player_submits_purchase_request_api(self):
        """POST /api/wallets/purchase-requests/"""
        self.client.force_authenticate(user=self.player)
        url = reverse('wallets:coin-purchase-requests-list-create')
        payload = {
            "amount": "500.00",
            "payment_mode": "UPI",
            "payment_reference": "UPI/2026/88129",
            "user_notes": "Paid via PhonePe"
        }
        response = self.client.post(url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['amount'], '500.00')
        self.assertEqual(response.data['data']['status'], 'PENDING')
        self.assertEqual(response.data['data']['player_username'], 'player_api')
        self.assertEqual(response.data['data']['agent_username'], 'agent_api')

    def test_agent_views_pending_purchase_requests_api(self):
        """GET /api/wallets/purchase-requests/?status=PENDING"""
        UserCoinPurchaseService.submit_purchase_request(self.player, {"amount": Decimal('200.00')})

        self.client.force_authenticate(user=self.agent)
        url = reverse('wallets:coin-purchase-requests-list-create')
        response = self.client.get(f"{url}?status=PENDING")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['count'], 1)

    def test_agent_approves_purchase_request_api(self):
        """POST /api/wallets/purchase-requests/<id>/approve/"""
        coin_req = UserCoinPurchaseService.submit_purchase_request(
            self.player,
            {"amount": Decimal('350.00')}
        )

        self.client.force_authenticate(user=self.agent)
        url = reverse('wallets:agent-approve-coin-purchase-request', kwargs={'request_id': coin_req.id})
        response = self.client.post(url, {"agent_remarks": "Received payment via GPay"}, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['request']['status'], 'APPROVED')
        self.assertEqual(response.data['data']['transferred_coins'], '350.00')
        self.assertEqual(response.data['data']['player_available_balance'], '350.00')
        self.assertEqual(response.data['data']['agent_available_balance'], '1150.00')

    def test_agent_insufficient_balance_api_400(self):
        """Attempting to approve request exceeding agent wallet returns HTTP 400."""
        # Request 2,000 when agent has 1,500
        coin_req = UserCoinPurchaseService.submit_purchase_request(
            self.player,
            {"amount": Decimal('2000.00')}
        )

        self.client.force_authenticate(user=self.agent)
        url = reverse('wallets:agent-approve-coin-purchase-request', kwargs={'request_id': coin_req.id})
        response = self.client.post(url, {"agent_remarks": "Approve overdrawn"}, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(response.data['success'])
        self.assertIn("Insufficient wallet balance", str(response.data['errors']))

    def test_agent_rejects_purchase_request_api(self):
        """POST /api/wallets/purchase-requests/<id>/reject/"""
        coin_req = UserCoinPurchaseService.submit_purchase_request(
            self.player,
            {"amount": Decimal('100.00')}
        )

        self.client.force_authenticate(user=self.agent)
        url = reverse('wallets:agent-reject-coin-purchase-request', kwargs={'request_id': coin_req.id})
        response = self.client.post(url, {"agent_remarks": "Invalid transaction screenshot"}, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['status'], 'REJECTED')
        self.assertEqual(response.data['data']['agent_remarks'], 'Invalid transaction screenshot')

    def test_cross_agent_isolation_api_403(self):
        """Other agent attempting to approve another agent's user request returns HTTP 403."""
        coin_req = UserCoinPurchaseService.submit_purchase_request(
            self.player,
            {"amount": Decimal('100.00')}
        )

        self.client.force_authenticate(user=self.other_agent)
        url = reverse('wallets:agent-approve-coin-purchase-request', kwargs={'request_id': coin_req.id})
        response = self.client.post(url, {"agent_remarks": "Unauthorized approval attempt"}, format='json')

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


# ============================================================================
# User Coin Selling Module Tests (Player -> Assigned Agent Selling / Cashout Flow)
# ============================================================================

class UserCoinSellingServiceTests(TestCase):
    """
    Unit tests for UserCoinSellingService:
    1. Reserves requested coins in user wallet (lock_coins).
    2. Prevents spending reserved coins.
    3. Notifies assigned agent.
    4. Two-step approval (approved -> payment confirmed).
    5. One-step approval with payment reference.
    6. Rejection releases reserved coins back to user available balance.
    7. Prevents double processing.
    8. Enforces downline agent isolation.
    """

    def setUp(self):
        self.agent_alpha = User.objects.create_user(
            username="agent_alpha_s",
            email="agent_alpha_s@test.com",
            phone="+919811111111",
            name="Agent Alpha S",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        AgentProfile.objects.get_or_create(user=self.agent_alpha, defaults={'agent_code': 'AGT-ALPHA-01'})
        WalletService.credit_coins(self.agent_alpha, Decimal('1000.00'), description="Agent Alpha Initial Balance")
        self.agent_alpha.wallet.refresh_from_db()

        self.agent_beta = User.objects.create_user(
            username="agent_beta_s",
            email="agent_beta_s@test.com",
            phone="+919822222222",
            name="Agent Beta S",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        AgentProfile.objects.get_or_create(user=self.agent_beta, defaults={'agent_code': 'AGT-BETA-02'})
        WalletService.credit_coins(self.agent_beta, Decimal('500.00'), description="Agent Beta Initial Balance")
        self.agent_beta.wallet.refresh_from_db()

        self.player = User.objects.create_user(
            username="player_seller",
            email="seller@test.com",
            phone="+919833333333",
            name="Player Seller",
            password="PlayerPassword123!",
            role=User.Role.USER
        )
        profile = getattr(self.player, 'user_profile', None)
        if not profile:
            profile = UserProfile.objects.create(user=self.player, agent=self.agent_alpha)
        else:
            profile.agent = self.agent_alpha
            profile.save(update_fields=['agent'])
        self.player.refresh_from_db()

        # Fund player with 500 coins
        WalletService.credit_coins(self.player, Decimal('500.00'), description="Player Initial Balance")
        self.player.wallet.refresh_from_db()

    def test_submit_selling_request_reserves_coins_and_notifies_agent(self):
        """
        Business flow 1, 2, 3, 4:
        - Player enters coins to sell (200.00).
        - Backend reserves coins: available decreases by 200, locked increases by 200.
        - Total balance unchanged (500.00).
        - Status is PENDING.
        - Agent receives in-app notification.
        """
        initial_avail = self.player.wallet.available_coins
        self.assertEqual(initial_avail, Decimal('500.00'))

        selling_req = UserCoinSellingService.submit_selling_request(
            user=self.player,
            data={
                "amount": Decimal('200.00'),
                "payout_mode": "UPI",
                "upi_id": "seller@oksbi",
                "user_notes": "Redeeming 200 coins for Diwali"
            }
        )

        self.assertEqual(selling_req.status, CoinSellingRequest.Status.PENDING)
        self.assertTrue(selling_req.request_id.startswith("USR-"))
        self.assertEqual(selling_req.amount, Decimal('200.00'))
        self.assertEqual(selling_req.agent, self.agent_alpha)

        # Check user wallet balance: coins reserved!
        self.player.wallet.refresh_from_db()
        self.assertEqual(self.player.wallet.available_coins, Decimal('300.00'))
        self.assertEqual(self.player.wallet.locked_coins, Decimal('200.00'))
        self.assertEqual(self.player.wallet.total_balance, Decimal('500.00'))

        # Check ledger has LOCK transaction
        lock_tx = WalletTransaction.objects.filter(
            user=self.player,
            transaction_type=WalletTransaction.TransactionType.LOCK,
            reference_id=selling_req.request_id
        ).first()
        self.assertIsNotNone(lock_tx)
        self.assertEqual(lock_tx.amount, Decimal('200.00'))
        self.assertEqual(lock_tx.available_balance_after, Decimal('300.00'))
        self.assertEqual(lock_tx.locked_balance_after, Decimal('200.00'))

        # Check agent notified
        agent_notif = Notification.objects.filter(
            user=self.agent_alpha,
            title="New Coin Selling Request"
        ).first()
        self.assertIsNotNone(agent_notif)
        self.assertIn("200", agent_notif.message)

    def test_submit_selling_request_insufficient_balance_fails(self):
        """Cannot submit request exceeding available balance."""
        with self.assertRaises(InsufficientBalanceException):
            UserCoinSellingService.submit_selling_request(
                user=self.player,
                data={"amount": Decimal('600.00')}  # Player only has 500
            )

        # Balances remain untouched
        self.player.wallet.refresh_from_db()
        self.assertEqual(self.player.wallet.available_coins, Decimal('500.00'))
        self.assertEqual(self.player.wallet.locked_coins, Decimal('0.00'))

    def test_approve_selling_request_two_step_workflow(self):
        """
        Business flow 6, 7, 8, 9:
        - Request submitted -> 200 coins reserved.
        - Agent approves -> coins transferred from user's locked balance to agent's wallet.
          Status transitions to PAYMENT_PENDING.
        - Agent confirms external fiat payment with UTR -> status transitions to PAYMENT_COMPLETED.
        """
        selling_req = UserCoinSellingService.submit_selling_request(
            user=self.player,
            data={"amount": Decimal('200.00'), "upi_id": "seller@okaxis"}
        )

        # Agent approves without payment reference (approval step)
        req, s_tx, r_tx = UserCoinSellingService.approve_selling_request(
            request_id=selling_req.id,
            agent_user=self.agent_alpha,
            agent_remarks="Approved by Agent Alpha. Initiating IMPS transfer."
        )

        self.assertEqual(req.status, CoinSellingRequest.Status.PAYMENT_PENDING)
        self.assertIsNotNone(req.approved_at)

        # Balances after approval:
        # Player locked coins: 200 -> 0 (given up in exchange for fiat)
        # Player available coins: 300 (untouched)
        self.player.wallet.refresh_from_db()
        self.assertEqual(self.player.wallet.locked_coins, Decimal('0.00'))
        self.assertEqual(self.player.wallet.available_coins, Decimal('300.00'))

        # Agent available coins: 1000 + 200 = 1200
        self.agent_alpha.wallet.refresh_from_db()
        self.assertEqual(self.agent_alpha.wallet.available_coins, Decimal('1200.00'))

        # Check ledger entries
        self.assertEqual(s_tx.transaction_type, WalletTransaction.TransactionType.DEBIT)
        self.assertEqual(r_tx.transaction_type, WalletTransaction.TransactionType.CREDIT)

        # Now Agent confirms payment (step 8)
        req_completed = UserCoinSellingService.confirm_payment(
            request_id=selling_req.id,
            agent_user=self.agent_alpha,
            payment_reference="UPI/20261119/AXIS/123456789",
            payment_mode="UPI",
            agent_remarks="Payment successfully settled."
        )

        self.assertEqual(req_completed.status, CoinSellingRequest.Status.PAYMENT_COMPLETED)
        self.assertEqual(req_completed.payment_reference, "UPI/20261119/AXIS/123456789")
        self.assertIsNotNone(req_completed.payment_confirmed_at)

        # Player received payment completed notification
        p_notif = Notification.objects.filter(
            user=self.player,
            title="Coin Selling Payment Completed"
        ).first()
        self.assertIsNotNone(p_notif)
        self.assertIn("123456789", p_notif.message)

    def test_approve_selling_request_one_step_with_payment(self):
        """
        Agent approves and directly provides payment reference:
        Status immediately transitions to PAYMENT_COMPLETED.
        """
        selling_req = UserCoinSellingService.submit_selling_request(
            user=self.player,
            data={"amount": Decimal('150.00'), "upi_id": "seller@okhdfc"}
        )

        req, s_tx, r_tx = UserCoinSellingService.approve_selling_request(
            request_id=selling_req.id,
            agent_user=self.agent_alpha,
            payment_reference="IMPS9876543210",
            payment_mode="BANK_TRANSFER",
            agent_remarks="Approved and transferred via IMPS"
        )

        self.assertEqual(req.status, CoinSellingRequest.Status.PAYMENT_COMPLETED)
        self.assertEqual(req.payment_reference, "IMPS9876543210")
        self.assertIsNotNone(req.approved_at)
        self.assertIsNotNone(req.payment_confirmed_at)

        self.player.wallet.refresh_from_db()
        self.assertEqual(self.player.wallet.locked_coins, Decimal('0.00'))
        self.assertEqual(self.player.wallet.available_coins, Decimal('350.00'))

        self.agent_alpha.wallet.refresh_from_db()
        self.assertEqual(self.agent_alpha.wallet.available_coins, Decimal('1150.00'))

    def test_reject_selling_request_releases_reserved_coins(self):
        """
        Business flow 6, 10:
        On rejection, reserved coins are released back to available balance.
        """
        selling_req = UserCoinSellingService.submit_selling_request(
            user=self.player,
            data={"amount": Decimal('200.00'), "upi_id": "seller@fakebank"}
        )

        # Verify coins are locked
        self.player.wallet.refresh_from_db()
        self.assertEqual(self.player.wallet.available_coins, Decimal('300.00'))
        self.assertEqual(self.player.wallet.locked_coins, Decimal('200.00'))

        # Agent rejects
        req = UserCoinSellingService.reject_selling_request(
            request_id=selling_req.id,
            agent_user=self.agent_alpha,
            agent_remarks="Bank IFSC code invalid."
        )

        self.assertEqual(req.status, CoinSellingRequest.Status.REJECTED)
        self.assertIsNotNone(req.rejected_at)

        # Verify coins released back to available balance
        self.player.wallet.refresh_from_db()
        self.assertEqual(self.player.wallet.available_coins, Decimal('500.00'))
        self.assertEqual(self.player.wallet.locked_coins, Decimal('0.00'))

        # Agent balance untouched
        self.agent_alpha.wallet.refresh_from_db()
        self.assertEqual(self.agent_alpha.wallet.available_coins, Decimal('1000.00'))

        # UNLOCK ledger transaction created
        unlock_tx = WalletTransaction.objects.filter(
            user=self.player,
            transaction_type=WalletTransaction.TransactionType.UNLOCK,
            reference_id=selling_req.request_id
        ).first()
        self.assertIsNotNone(unlock_tx)
        self.assertEqual(unlock_tx.amount, Decimal('200.00'))

    def test_player_cancels_pending_selling_request(self):
        """Player can cancel their own pending selling request and recover reserved coins."""
        selling_req = UserCoinSellingService.submit_selling_request(
            user=self.player,
            data={"amount": Decimal('100.00')}
        )

        req = UserCoinSellingService.cancel_selling_request(
            request_id=selling_req.id,
            user=self.player,
            cancel_reason="Changed my mind"
        )

        self.assertEqual(req.status, CoinSellingRequest.Status.CANCELLED)
        self.player.wallet.refresh_from_db()
        self.assertEqual(self.player.wallet.available_coins, Decimal('500.00'))
        self.assertEqual(self.player.wallet.locked_coins, Decimal('0.00'))

    def test_double_processing_prevented(self):
        """Cannot approve or reject an already processed request."""
        selling_req = UserCoinSellingService.submit_selling_request(
            user=self.player,
            data={"amount": Decimal('100.00')}
        )

        # Approve once
        UserCoinSellingService.approve_selling_request(
            request_id=selling_req.id,
            agent_user=self.agent_alpha,
            payment_reference="UTR123"
        )

        # Attempt to approve again
        with self.assertRaises(ValidationError):
            UserCoinSellingService.approve_selling_request(
                request_id=selling_req.id,
                agent_user=self.agent_alpha
            )

        # Attempt to reject an already approved request
        with self.assertRaises(ValidationError):
            UserCoinSellingService.reject_selling_request(
                request_id=selling_req.id,
                agent_user=self.agent_alpha,
                agent_remarks="Reject after approval"
            )

    def test_cross_agent_isolation_enforced(self):
        """Agent Beta cannot approve or reject Player Seller's request (assigned to Agent Alpha)."""
        selling_req = UserCoinSellingService.submit_selling_request(
            user=self.player,
            data={"amount": Decimal('100.00')}
        )

        # Agent Beta attempts to approve
        with self.assertRaises(PermissionDenied):
            UserCoinSellingService.approve_selling_request(
                request_id=selling_req.id,
                agent_user=self.agent_beta
            )

        # Agent Beta attempts to reject
        with self.assertRaises(PermissionDenied):
            UserCoinSellingService.reject_selling_request(
                request_id=selling_req.id,
                agent_user=self.agent_beta,
                agent_remarks="Unauthorized rejection"
            )


class UserCoinSellingAPITests(APITestCase):
    """
    Integration tests for User Coin Selling REST APIs:
    - POST /api/wallets/selling-requests/
    - GET /api/wallets/selling-requests/
    - GET /api/wallets/selling-requests/<id>/
    - POST /api/wallets/selling-requests/<id>/approve/
    - POST /api/wallets/selling-requests/<id>/confirm-payment/
    - POST /api/wallets/selling-requests/<id>/reject/
    - POST /api/wallets/selling-requests/<id>/cancel/
    """

    def setUp(self):
        self.agent = User.objects.create_user(
            username="agent_gamma",
            email="agent_gamma@test.com",
            phone="+919844444444",
            name="Agent Gamma",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        AgentProfile.objects.get_or_create(user=self.agent, defaults={'agent_code': 'AGT-GAMMA-03'})
        WalletService.credit_coins(self.agent, Decimal('2000.00'))
        self.agent.wallet.refresh_from_db()

        self.other_agent = User.objects.create_user(
            username="agent_delta",
            email="agent_delta@test.com",
            phone="+919855555555",
            name="Agent Delta",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        AgentProfile.objects.get_or_create(user=self.other_agent, defaults={'agent_code': 'AGT-DELTA-04'})
        WalletService.credit_coins(self.other_agent, Decimal('1000.00'))
        self.other_agent.wallet.refresh_from_db()

        self.player = User.objects.create_user(
            username="player_api_seller",
            email="player_api_seller@test.com",
            phone="+919866666666",
            name="Player API Seller",
            password="PlayerPassword123!",
            role=User.Role.USER
        )
        profile = getattr(self.player, 'user_profile', None)
        if not profile:
            profile = UserProfile.objects.create(user=self.player, agent=self.agent)
        else:
            profile.agent = self.agent
            profile.save(update_fields=['agent'])
        self.player.refresh_from_db()

        WalletService.credit_coins(self.player, Decimal('600.00'))
        self.player.wallet.refresh_from_db()

    def test_player_submits_selling_request_api_success(self):
        """POST /api/wallets/selling-requests/ -> 201 Created."""
        self.client.force_authenticate(user=self.player)
        url = reverse('wallets:coin-selling-requests-list-create')
        payload = {
            "amount": "200.00",
            "payout_mode": "UPI",
            "upi_id": "apiseller@okaxis",
            "user_notes": "Cash out 200 coins"
        }
        response = self.client.post(url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['amount'], '200.00')
        self.assertEqual(response.data['data']['status'], 'PENDING')
        self.assertEqual(response.data['data']['upi_id'], 'apiseller@okaxis')

        # Check coins reserved in player wallet
        self.player.wallet.refresh_from_db()
        self.assertEqual(self.player.wallet.available_coins, Decimal('400.00'))
        self.assertEqual(self.player.wallet.locked_coins, Decimal('200.00'))

    def test_player_submits_selling_request_insufficient_balance_api_400(self):
        """Selling request exceeding available balance returns 400 Bad Request."""
        self.client.force_authenticate(user=self.player)
        url = reverse('wallets:coin-selling-requests-list-create')
        payload = {
            "amount": "9999.00",
            "payout_mode": "UPI",
            "upi_id": "apiseller@okaxis"
        }
        response = self.client.post(url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(response.data['success'])

    def test_agent_lists_downline_selling_requests_api(self):
        """GET /api/wallets/selling-requests/ -> returns agent's downline requests."""
        UserCoinSellingService.submit_selling_request(
            user=self.player,
            data={"amount": Decimal('100.00'), "upi_id": "test@upi"}
        )

        self.client.force_authenticate(user=self.agent)
        url = reverse('wallets:coin-selling-requests-list-create')
        response = self.client.get(url, {"status": "PENDING"})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['count'], 1)
        self.assertEqual(response.data['data']['results'][0]['amount'], '100.00')

    def test_agent_approves_and_confirms_payment_api(self):
        """POST /api/wallets/selling-requests/<id>/approve/ and /confirm-payment/."""
        selling_req = UserCoinSellingService.submit_selling_request(
            user=self.player,
            data={"amount": Decimal('250.00'), "upi_id": "test@upi"}
        )

        # 1. Approve
        self.client.force_authenticate(user=self.agent)
        approve_url = reverse('wallets:agent-approve-coin-selling-request', kwargs={'request_id': selling_req.id})
        approve_resp = self.client.post(approve_url, {"agent_remarks": "Approved. Sending payment now."}, format='json')

        self.assertEqual(approve_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(approve_resp.data['success'])
        self.assertEqual(approve_resp.data['data']['request']['status'], 'PAYMENT_PENDING')

        # 2. Confirm payment
        confirm_url = reverse('wallets:agent-confirm-payment-coin-selling-request', kwargs={'request_id': selling_req.id})
        confirm_resp = self.client.post(confirm_url, {
            "payment_reference": "UTR9988776655",
            "payment_mode": "UPI",
            "agent_remarks": "UTR verified with bank"
        }, format='json')

        self.assertEqual(confirm_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(confirm_resp.data['success'])
        self.assertEqual(confirm_resp.data['data']['status'], 'PAYMENT_COMPLETED')
        self.assertEqual(confirm_resp.data['data']['payment_reference'], 'UTR9988776655')

    def test_agent_rejects_selling_request_api(self):
        """POST /api/wallets/selling-requests/<id>/reject/ releases reserved coins."""
        selling_req = UserCoinSellingService.submit_selling_request(
            user=self.player,
            data={"amount": Decimal('150.00'), "upi_id": "bad@upi"}
        )

        self.client.force_authenticate(user=self.agent)
        url = reverse('wallets:agent-reject-coin-selling-request', kwargs={'request_id': selling_req.id})
        response = self.client.post(url, {"agent_remarks": "Invalid UPI account details"}, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['status'], 'REJECTED')

        # Verify player wallet recovered 150 coins
        self.player.wallet.refresh_from_db()
        self.assertEqual(self.player.wallet.available_coins, Decimal('600.00'))
        self.assertEqual(self.player.wallet.locked_coins, Decimal('0.00'))

    def test_player_cancels_selling_request_api(self):
        """POST /api/wallets/selling-requests/<id>/cancel/."""
        selling_req = UserCoinSellingService.submit_selling_request(
            user=self.player,
            data={"amount": Decimal('100.00'), "upi_id": "test@upi"}
        )

        self.client.force_authenticate(user=self.player)
        url = reverse('wallets:user-cancel-coin-selling-request', kwargs={'request_id': selling_req.id})
        response = self.client.post(url, {"cancel_reason": "No longer needed"}, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['status'], 'CANCELLED')

        self.player.wallet.refresh_from_db()
        self.assertEqual(self.player.wallet.available_coins, Decimal('600.00'))
        self.assertEqual(self.player.wallet.locked_coins, Decimal('0.00'))

    def test_cross_agent_cannot_approve_selling_request_api_403(self):
        """Other agent attempting to approve returns 403 Forbidden."""
        selling_req = UserCoinSellingService.submit_selling_request(
            user=self.player,
            data={"amount": Decimal('100.00'), "upi_id": "test@upi"}
        )

        self.client.force_authenticate(user=self.other_agent)
        url = reverse('wallets:agent-approve-coin-selling-request', kwargs={'request_id': selling_req.id})
        response = self.client.post(url, {"agent_remarks": "Unauthorized approval"}, format='json')

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


