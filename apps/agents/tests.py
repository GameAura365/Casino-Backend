from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.agents.models import AgentProfile, AgentCoinRequest, AgentPasswordResetRequest, AgentSession
from apps.agents.services import AgentService, AgentCoinPurchaseService
from apps.notifications.models import Notification
from apps.wallets.models import Wallet, WalletTransaction
from rest_framework_simplejwt.tokens import RefreshToken

User = get_user_model()


class AgentCoinPurchaseServiceTests(TestCase):
    """
    Unit tests for AgentCoinPurchaseService business logic:
    - Submission
    - Admin in-app notifications
    - Concurrency-safe approval with wallet allocation and ledger entry
    - Duplicate approval prevention
    - Rejection without coin allocation
    """

    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin_user",
            email="admin@test.com",
            phone="+919811111111",
            name="Admin User",
            password="AdminPassword123!",
            role=User.Role.ADMIN
        )

        self.agent = User.objects.create_user(
            username="agent_user",
            email="agent@test.com",
            phone="+919822222222",
            name="Agent User",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        self.agent_profile, _ = AgentProfile.objects.get_or_create(
            user=self.agent,
            defaults={'agent_code': 'AG_TEST_01'}
        )

    def test_agent_submits_coin_request_and_admin_notified(self):
        """
        Business flow 1, 2, 3:
        Agent submits request -> PENDING status -> Admin receives in-app notification.
        """
        data = {
            "amount": Decimal('5000.00'),
            "payment_reference": "WIRE-REF-99812",
            "payment_mode": "BANK_TRANSFER",
            "agent_notes": "Urgent weekend tournament bank transfer deposit"
        }

        coin_req = AgentCoinPurchaseService.submit_coin_request(self.agent, data)

        self.assertIsNotNone(coin_req.id)
        self.assertTrue(coin_req.request_id.startswith("ACR-"))
        self.assertEqual(coin_req.amount, Decimal('5000.00'))
        self.assertEqual(coin_req.status, AgentCoinRequest.Status.PENDING)
        self.assertEqual(coin_req.payment_reference, "WIRE-REF-99812")

        # 3. Verify Admin received in-app notification
        admin_notifications = Notification.objects.filter(user=self.admin)
        self.assertTrue(admin_notifications.exists())
        self.assertIn("New Agent Coin Purchase Request", admin_notifications.first().title)
        self.assertIn(coin_req.request_id, admin_notifications.first().message)

        # Verify Agent received acknowledgment notification
        agent_notifications = Notification.objects.filter(user=self.agent)
        self.assertTrue(agent_notifications.exists())
        self.assertIn("Submitted", agent_notifications.first().title)

    def test_submit_rejects_non_positive_amount(self):
        with self.assertRaises(ValidationError):
            AgentCoinPurchaseService.submit_coin_request(self.agent, {"amount": Decimal('0.00')})

        with self.assertRaises(ValidationError):
            AgentCoinPurchaseService.submit_coin_request(self.agent, {"amount": Decimal('-500.00')})

    def test_admin_approves_request_allocates_coins_and_notifies_agent(self):
        """
        Business flow 5, 6, 8:
        Admin approves -> Status APPROVED -> Coins credited to wallet -> Ledger entry -> Agent notified.
        """
        coin_req = AgentCoinPurchaseService.submit_coin_request(
            self.agent,
            {"amount": Decimal('2500.00'), "payment_reference": "TX-1001"}
        )

        initial_wallet_balance = self.agent.wallet.available_coins

        # Admin approves
        approved_req, tx = AgentCoinPurchaseService.approve_coin_request(
            request_id=coin_req.id,
            admin_user=self.admin,
            admin_remarks="Payment verified in bank account"
        )

        # Status & audit trail checks
        self.assertEqual(approved_req.status, AgentCoinRequest.Status.APPROVED)
        self.assertEqual(approved_req.processed_by, self.admin)
        self.assertIsNotNone(approved_req.processed_at)
        self.assertEqual(approved_req.admin_remarks, "Payment verified in bank account")

        # Wallet balance check
        self.agent.wallet.refresh_from_db()
        self.assertEqual(self.agent.wallet.available_coins, initial_wallet_balance + Decimal('2500.00'))

        # Ledger transaction check
        self.assertEqual(tx.amount, Decimal('2500.00'))
        self.assertEqual(tx.transaction_type, WalletTransaction.TransactionType.CREDIT)
        self.assertEqual(tx.reference_id, approved_req.request_id)
        self.assertEqual(tx.performed_by, self.admin)

        # Agent notification check
        approval_notif = Notification.objects.filter(
            user=self.agent,
            title__icontains="Approved"
        ).first()
        self.assertIsNotNone(approval_notif)
        self.assertIn("available in your wallet", approval_notif.message)

    def test_prevent_duplicate_approvals(self):
        """
        Requirement: Prevent duplicate approvals.
        Once approved, attempting to approve again must be rejected with ValidationError.
        """
        coin_req = AgentCoinPurchaseService.submit_coin_request(
            self.agent,
            {"amount": Decimal('1000.00')}
        )

        # First approval succeeds
        AgentCoinPurchaseService.approve_coin_request(coin_req.id, self.admin)

        # Second approval MUST raise ValidationError
        with self.assertRaises(ValidationError) as ctx:
            AgentCoinPurchaseService.approve_coin_request(coin_req.id, self.admin)

        self.assertIn("cannot be approved because it has already been processed", str(ctx.exception))

    def test_admin_rejects_request_records_reason_no_coins_credited(self):
        """
        Business flow 5, 7, 8:
        Admin rejects -> Status REJECTED -> No coins credited -> Agent notified with reason.
        """
        coin_req = AgentCoinPurchaseService.submit_coin_request(
            self.agent,
            {"amount": Decimal('3000.00')}
        )

        initial_balance = self.agent.wallet.available_coins

        rejected_req = AgentCoinPurchaseService.reject_coin_request(
            request_id=coin_req.id,
            admin_user=self.admin,
            admin_remarks="Invalid transaction receipt reference"
        )

        self.assertEqual(rejected_req.status, AgentCoinRequest.Status.REJECTED)
        self.assertEqual(rejected_req.processed_by, self.admin)
        self.assertEqual(rejected_req.admin_remarks, "Invalid transaction receipt reference")

        # Ensure no coins credited
        self.agent.wallet.refresh_from_db()
        self.assertEqual(self.agent.wallet.available_coins, initial_balance)

        # Ensure ledger does NOT have a credit for this request
        self.assertFalse(
            WalletTransaction.objects.filter(reference_id=rejected_req.request_id).exists()
        )

        # Verify rejection notification
        rejection_notif = Notification.objects.filter(
            user=self.agent,
            title__icontains="Rejected"
        ).first()
        self.assertIsNotNone(rejection_notif)
        self.assertIn("Invalid transaction receipt reference", rejection_notif.message)


class AgentCoinPurchaseAPITests(APITestCase):
    """
    Integration tests for DRF Agent Coin Purchase Endpoints & Permissions.
    """

    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin_api",
            email="admin_api@test.com",
            phone="+919833333331",
            name="Admin API",
            password="AdminPassword123!",
            role=User.Role.ADMIN
        )

        self.agent_a = User.objects.create_user(
            username="agent_a",
            email="agent_a@test.com",
            phone="+919833333332",
            name="Agent Alpha",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        AgentProfile.objects.get_or_create(user=self.agent_a, defaults={'agent_code': 'AG_ALPHA'})

        self.agent_b = User.objects.create_user(
            username="agent_b",
            email="agent_b@test.com",
            phone="+919833333333",
            name="Agent Beta",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )
        AgentProfile.objects.get_or_create(user=self.agent_b, defaults={'agent_code': 'AG_BETA'})

    def test_agent_submits_coin_request_api(self):
        """POST /api/agents/coin-requests/"""
        self.client.force_authenticate(user=self.agent_a)
        url = reverse('agents:agent-coin-requests-list-create')
        payload = {
            "amount": "2000.00",
            "payment_reference": "NEFT-99120",
            "payment_mode": "IMPS",
            "agent_notes": "Weekend replenishment"
        }
        response = self.client.post(url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['amount'], '2000.00')
        self.assertEqual(response.data['data']['status'], 'PENDING')
        self.assertEqual(response.data['data']['agent_username'], 'agent_a')

    def test_admin_views_pending_requests_api(self):
        """GET /api/agents/coin-requests/?status=PENDING"""
        AgentCoinPurchaseService.submit_coin_request(self.agent_a, {"amount": Decimal('1500.00')})

        self.client.force_authenticate(user=self.admin)
        url = reverse('agents:agent-coin-requests-list-create')
        response = self.client.get(f"{url}?status=PENDING")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['count'], 1)

    def test_admin_approves_coin_request_api(self):
        """POST /api/agents/coin-requests/<id>/approve/"""
        coin_req = AgentCoinPurchaseService.submit_coin_request(
            self.agent_a,
            {"amount": Decimal('1000.00')}
        )

        self.client.force_authenticate(user=self.admin)
        url = reverse('agents:admin-approve-coin-request', kwargs={'request_id': coin_req.id})
        response = self.client.post(url, {"admin_remarks": "Approved by Finance"}, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['request']['status'], 'APPROVED')
        self.assertIn("ledger_transaction_id", response.data['data'])

        # Check Agent wallet was credited
        self.agent_a.wallet.refresh_from_db()
        self.assertEqual(self.agent_a.wallet.available_coins, Decimal('1000.00'))

    def test_duplicate_approval_api_rejected_400(self):
        """Subsequent approval attempt returns HTTP 400."""
        coin_req = AgentCoinPurchaseService.submit_coin_request(
            self.agent_a,
            {"amount": Decimal('800.00')}
        )

        self.client.force_authenticate(user=self.admin)
        url = reverse('agents:admin-approve-coin-request', kwargs={'request_id': coin_req.id})

        # First approval
        resp1 = self.client.post(url, {"admin_remarks": "Approved first time"}, format='json')
        self.assertEqual(resp1.status_code, status.HTTP_200_OK)

        # Second approval
        resp2 = self.client.post(url, {"admin_remarks": "Approved duplicate"}, format='json')
        self.assertEqual(resp2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(resp2.data['success'])
        self.assertIn("already been processed", str(resp2.data['errors']))

    def test_admin_rejects_coin_request_api(self):
        """POST /api/agents/coin-requests/<id>/reject/"""
        coin_req = AgentCoinPurchaseService.submit_coin_request(
            self.agent_a,
            {"amount": Decimal('1200.00')}
        )

        self.client.force_authenticate(user=self.admin)
        url = reverse('agents:admin-reject-coin-request', kwargs={'request_id': coin_req.id})
        response = self.client.post(url, {"admin_remarks": "Payment receipt mismatch"}, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['status'], 'REJECTED')
        self.assertEqual(response.data['data']['admin_remarks'], 'Payment receipt mismatch')

        # Balance remains zero
        self.agent_a.wallet.refresh_from_db()
        self.assertEqual(self.agent_a.wallet.available_coins, Decimal('0.00'))

    def test_agent_blocked_from_approving_request_403(self):
        """Agent cannot approve requests (403 Forbidden)."""
        coin_req = AgentCoinPurchaseService.submit_coin_request(
            self.agent_a,
            {"amount": Decimal('500.00')}
        )

        self.client.force_authenticate(user=self.agent_a)
        url = reverse('agents:admin-approve-coin-request', kwargs={'request_id': coin_req.id})
        response = self.client.post(url, {"admin_remarks": "Self-approval attempt"}, format='json')

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


    def test_agent_cannot_view_another_agents_request_403(self):
        """Agent B cannot view Agent A's coin purchase request."""
        coin_req = AgentCoinPurchaseService.submit_coin_request(
            self.agent_a,
            {"amount": Decimal('500.00')}
        )

        self.client.force_authenticate(user=self.agent_b)
        url = reverse('agents:agent-coin-request-detail', kwargs={'request_id': coin_req.id})
        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class AdminAndAgentAccountManagementTests(APITestCase):
    """
    Automated test suite for Admin & Agent Account Management and Authentication:
    1. Admin Creates Agent (validation, uniqueness, password hashing, flags, wallet)
    2. Agent First-Time Login (must_change_password enforcement, restricted token)
    3. Normal Agent Login (username and normalized phone, JWT issuance, session tracking)
    4. Agent Forgot-Password Request (generic response, admin notification, duplicate prevention)
    5. Admin Management of Password Requests (listing, approval, rejection, token generation)
    6. Agent Password Change (validation, token usage, session invalidation)
    7. Admin Direct Reset & Account Activation/Deactivation
    8. Agent Logout & Session Revocation
    """

    def setUp(self):
        # Platform Administrator
        self.admin = User.objects.create_user(
            username="master_admin",
            email="admin@platform.com",
            phone="+919800000001",
            name="Platform SuperAdmin",
            password="AdminSecret123#",
            role=User.Role.ADMIN
        )

        # Pre-existing Agent for testing logins and resets
        self.existing_agent = User.objects.create_user(
            username="test_agent_alpha",
            email="agent_alpha@test.com",
            phone="+919800000002",
            name="Alpha Agent",
            password="InitialPass123#",
            role=User.Role.AGENT
        )
        self.existing_agent.is_first_login = True
        self.existing_agent.must_change_password = True
        self.existing_agent.is_active = True
        self.existing_agent.save()

        self.agent_profile, _ = AgentProfile.objects.get_or_create(
            user=self.existing_agent,
            defaults={
                'agent_code': 'AG_ALPHA_01',
                'created_by': self.admin,
                'status': AgentProfile.Status.ACTIVE,
                'is_active': True
            }
        )
        Wallet.objects.get_or_create(user=self.existing_agent)

        # Regular user (player) to test unauthorized access
        self.regular_user = User.objects.create_user(
            username="regular_player",
            email="player@test.com",
            phone="+919800000003",
            name="Player One",
            password="PlayerPass123#",
            role=User.Role.USER
        )

    # ------------------------------------------------------------------------
    # 1. Admin Creates Agent Tests
    # ------------------------------------------------------------------------

    def test_01_admin_create_agent_success(self):
        """Admin creates agent with required fields; verifies flags, wallet, and profile."""
        self.client.force_authenticate(user=self.admin)
        url = "/api/admin/agents/create/"
        payload = {
            "name": "Beta Agent",
            "username": "beta_agent",
            "email": "beta@agent.com",
            "phone": "+919876543210",
            "password": "SecureAgent123#",
            "commission_percentage": "7.50",
            "notes": "Regional agent for North sector"
        }
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])

        agent_data = response.data['data']
        self.assertEqual(agent_data['username'], "beta_agent")
        self.assertEqual(agent_data['role'], "AGENT")
        self.assertTrue(agent_data['is_first_login'])
        self.assertTrue(agent_data['must_change_password'])
        self.assertTrue(agent_data['is_active'])

        # Verify password hash is never exposed in response
        self.assertNotIn('password', agent_data)
        self.assertNotIn('password_hash', agent_data)

        # Verify DB records
        created_user = User.objects.get(username="beta_agent")
        self.assertTrue(created_user.check_password("SecureAgent123#"))
        self.assertTrue(created_user.is_first_login)
        self.assertTrue(created_user.must_change_password)

        profile = created_user.agent_profile
        self.assertEqual(profile.created_by, self.admin)
        self.assertEqual(profile.status, AgentProfile.Status.ACTIVE)
        self.assertTrue(hasattr(created_user, 'wallet'))

    def test_02_admin_create_agent_duplicate_username(self):
        """Creating an agent with an existing username returns 400 Bad Request."""
        self.client.force_authenticate(user=self.admin)
        url = "/api/admin/agents/create/"
        payload = {
            "name": "Duplicate Agent",
            "username": "test_agent_alpha",
            "email": "diff_email@agent.com",
            "phone": "+919876549999",
            "password": "SecureAgent123#"
        }
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(response.data['success'])

    def test_03_admin_create_agent_duplicate_phone(self):
        """Creating an agent with an existing phone returns 400 Bad Request."""
        self.client.force_authenticate(user=self.admin)
        url = "/api/admin/agents/create/"
        payload = {
            "name": "Duplicate Phone Agent",
            "username": "new_unique_agent",
            "email": "unique@agent.com",
            "phone": "+919800000002",  # Already used by existing_agent
            "password": "SecureAgent123#"
        }
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_04_admin_create_agent_duplicate_email(self):
        """Creating an agent with an existing email returns 400 Bad Request."""
        self.client.force_authenticate(user=self.admin)
        url = "/api/admin/agents/create/"
        payload = {
            "name": "Duplicate Email Agent",
            "username": "new_unique_agent2",
            "email": "agent_alpha@test.com",  # Already used
            "phone": "+919876543299",
            "password": "SecureAgent123#"
        }
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_05_admin_create_agent_weak_password(self):
        """Weak password (less than 8 chars or missing numbers) is rejected with 400."""
        self.client.force_authenticate(user=self.admin)
        url = "/api/admin/agents/create/"
        payload = {
            "name": "Weak Pwd Agent",
            "username": "weak_agent",
            "email": "weak@agent.com",
            "phone": "+919876543288",
            "password": "short"
        }
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_06_non_admin_cannot_create_agent(self):
        """Non-admin callers (Agents and regular Users) receive 403 Forbidden."""
        self.client.force_authenticate(user=self.regular_user)
        url = "/api/admin/agents/create/"
        response = self.client.post(url, {"username": "foo"}, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        # Agent also cannot create other agents
        self.client.force_authenticate(user=self.existing_agent)
        response = self.client.post(url, {"username": "foo"}, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    # ------------------------------------------------------------------------
    # 2. Admin Management Views (List, Detail, Update, Toggle Status, Direct Reset)
    # ------------------------------------------------------------------------

    def test_07_admin_list_all_agents(self):
        """Admin can list all agents with filtering and search."""
        self.client.force_authenticate(user=self.admin)
        url = "/api/admin/agents/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertGreaterEqual(response.data['data']['count'], 1)

    def test_08_admin_get_agent_detail(self):
        """Admin views individual agent detail including wallet and profile metadata."""
        self.client.force_authenticate(user=self.admin)
        url = f"/api/admin/agents/{self.existing_agent.id}/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.data['data']
        self.assertEqual(data['username'], self.existing_agent.username)
        self.assertIn('agent_profile', data)
        self.assertIn('wallet_balance', data)
        self.assertEqual(data['agent_profile']['status'], 'ACTIVE')

    def test_09_admin_update_agent_details(self):
        """Admin updates agent metadata and commission percentage."""
        self.client.force_authenticate(user=self.admin)
        url = f"/api/admin/agents/{self.existing_agent.id}/update/"
        payload = {
            "name": "Updated Alpha Agent",
            "commission_percentage": "8.00",
            "notes": "Promoted to senior tier"
        }
        response = self.client.patch(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.existing_agent.refresh_from_db()
        self.assertEqual(self.existing_agent.name, "Updated Alpha Agent")
        self.assertEqual(self.existing_agent.agent_profile.commission_percentage, Decimal('8.00'))

    def test_10_admin_activate_deactivate_agent(self):
        """Admin deactivates an agent account; status becomes INACTIVE and is_active=False."""
        self.client.force_authenticate(user=self.admin)
        url = f"/api/admin/agents/{self.existing_agent.id}/status/"
        response = self.client.patch(url, {"is_active": False}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.existing_agent.refresh_from_db()
        self.assertFalse(self.existing_agent.is_active)
        self.assertEqual(self.existing_agent.agent_profile.status, AgentProfile.Status.INACTIVE)

    def test_11_deactivated_agent_cannot_login(self):
        """Deactivated agent cannot log in (returns 401 Unauthorized)."""
        self.existing_agent.is_active = False
        self.existing_agent.agent_profile.status = AgentProfile.Status.INACTIVE
        self.existing_agent.agent_profile.save()
        self.existing_agent.save()

        url = "/api/agent/login/"
        payload = {
            "username_or_phone": self.existing_agent.username,
            "password": "InitialPass123#"
        }
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIn("deactivated or suspended", str(response.data['message']).lower())

    def test_12_admin_direct_reset_password(self):
        """Admin directly resets agent password; sets must_change_password=True, no password in body."""
        self.client.force_authenticate(user=self.admin)
        url = f"/api/admin/agents/{self.existing_agent.id}/reset-password/"
        response = self.client.post(url, {"new_password": "AdminSetPass999#"}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])

        # Must not expose plaintext password in response
        self.assertNotIn("AdminSetPass999#", str(response.data))

        self.existing_agent.refresh_from_db()
        self.assertTrue(self.existing_agent.check_password("AdminSetPass999#"))
        self.assertTrue(self.existing_agent.must_change_password)

    # ------------------------------------------------------------------------
    # 3. Agent First-Time Login & Mandatory Password Change
    # ------------------------------------------------------------------------

    def test_13_agent_first_login_requires_password_change(self):
        """
        Agent with must_change_password=True logs in:
        Returns requires_password_change=True, access_token=null, and password_change_token.
        """
        url = "/api/agent/login/"
        payload = {
            "username_or_phone": self.existing_agent.username,
            "password": "InitialPass123#"
        }
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['requires_password_change'])
        self.assertIsNone(response.data['access_token'])
        self.assertIsNotNone(response.data.get('password_change_token'))

    def test_14_agent_blocked_from_protected_apis_before_password_change(self):
        """Agent with must_change_password=True cannot access protected agent APIs (403 Forbidden)."""
        self.client.force_authenticate(user=self.existing_agent)
        url = "/api/agent/profile/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("Password change required", str(response.data))

    def test_15_agent_changes_password_with_token(self):
        """Agent completes initial password change using password_change_token."""
        # 1. Login to get password_change_token
        login_res = self.client.post("/api/agent/login/", {
            "username_or_phone": self.existing_agent.username,
            "password": "InitialPass123#"
        }, format='json')
        change_token = login_res.data['password_change_token']

        # 2. Submit new password
        url = "/api/agent/change-password/"
        payload = {
            "password_change_token": change_token,
            "new_password": "MyNewSecurePassword2026#",
            "confirm_password": "MyNewSecurePassword2026#"
        }
        res = self.client.post(url, payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data['success'])

        # 3. Verify flags updated
        self.existing_agent.refresh_from_db()
        self.assertFalse(self.existing_agent.must_change_password)
        self.assertFalse(self.existing_agent.is_first_login)
        self.assertTrue(self.existing_agent.check_password("MyNewSecurePassword2026#"))

    def test_16_agent_cannot_change_to_same_password(self):
        """Agent cannot reuse the current password as the new password."""
        login_res = self.client.post("/api/agent/login/", {
            "username_or_phone": self.existing_agent.username,
            "password": "InitialPass123#"
        }, format='json')
        change_token = login_res.data['password_change_token']

        url = "/api/agent/change-password/"
        payload = {
            "password_change_token": change_token,
            "new_password": "InitialPass123#",
            "confirm_password": "InitialPass123#"
        }
        res = self.client.post(url, payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("same as your current password", str(res.data))

    # ------------------------------------------------------------------------
    # 4. Normal Agent Login Tests
    # ------------------------------------------------------------------------

    def test_17_agent_normal_login_with_username(self):
        """After password change, agent logs in with username; receives JWT and creates AgentSession."""
        self.existing_agent.must_change_password = False
        self.existing_agent.is_first_login = False
        self.existing_agent.save()

        url = "/api/agent/login/"
        payload = {
            "username_or_phone": self.existing_agent.username,
            "password": "InitialPass123#"
        }
        res = self.client.post(url, payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(res.data['requires_password_change'])
        self.assertIsNotNone(res.data['access_token'])
        self.assertIsNotNone(res.data['refresh_token'])
        self.assertIn('agent', res.data)
        self.assertIn('wallet', res.data)

        # Verify session record created
        self.assertTrue(AgentSession.objects.filter(agent=self.existing_agent, is_revoked=False).exists())

    def test_18_agent_normal_login_with_phone(self):
        """Agent can log in using normalized phone number."""
        self.existing_agent.must_change_password = False
        self.existing_agent.is_first_login = False
        self.existing_agent.save()

        url = "/api/agent/login/"
        # Provide phone with extra formatting (spaces and dashes)
        payload = {
            "username_or_phone": "+91 9800-000002",
            "password": "InitialPass123#"
        }
        res = self.client.post(url, payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(res.data['requires_password_change'])
        self.assertIsNotNone(res.data['access_token'])

    # ------------------------------------------------------------------------
    # 5. Agent Forgot Password & Admin Review Flow
    # ------------------------------------------------------------------------

    def test_19_agent_forgot_password_request(self):
        """Agent submits forgot-password request; creates PENDING record and notifies admin."""
        url = "/api/agent/forgot-password/"
        payload = {"username_or_phone": self.existing_agent.username}
        response = self.client.post(url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertIn("password reset request has been submitted", response.data['message'])

        # Verify reset request created in DB
        reset_req = AgentPasswordResetRequest.objects.filter(
            agent=self.existing_agent,
            request_status=AgentPasswordResetRequest.Status.PENDING
        ).first()
        self.assertIsNotNone(reset_req)

        # Verify admin received in-app notification
        admin_notif = Notification.objects.filter(
            user=self.admin,
            title__icontains="Forgot Password"
        ).first()
        self.assertIsNotNone(admin_notif)

    def test_20_agent_forgot_password_prevents_duplicate_active_requests(self):
        """Submitting multiple forgot-password requests does not create duplicate pending requests."""
        url = "/api/agent/forgot-password/"
        payload = {"username_or_phone": self.existing_agent.username}
        self.client.post(url, payload, format='json')
        self.client.post(url, payload, format='json')

        count = AgentPasswordResetRequest.objects.filter(
            agent=self.existing_agent,
            request_status=AgentPasswordResetRequest.Status.PENDING
        ).count()
        self.assertEqual(count, 1)

    def test_21_admin_views_password_reset_requests(self):
        """Admin can list and inspect password reset requests."""
        reset_req = AgentPasswordResetRequest.objects.create(
            agent=self.existing_agent,
            request_status=AgentPasswordResetRequest.Status.PENDING
        )

        self.client.force_authenticate(user=self.admin)
        # List
        res_list = self.client.get("/api/admin/agent-password-requests/")
        self.assertEqual(res_list.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(res_list.data['data']['count'], 1)

        # Detail
        res_detail = self.client.get(f"/api/admin/agent-password-requests/{reset_req.id}/")
        self.assertEqual(res_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(res_detail.data['data']['agent_username'], self.existing_agent.username)

    def test_22_admin_approves_password_reset_request(self):
        """Admin approves reset request; sets APPROVED, generates reset_token, sets must_change_password."""
        reset_req = AgentPasswordResetRequest.objects.create(
            agent=self.existing_agent,
            request_status=AgentPasswordResetRequest.Status.PENDING
        )

        self.client.force_authenticate(user=self.admin)
        url = f"/api/admin/agent-password-requests/{reset_req.id}/approve/"
        response = self.client.post(url, {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])

        reset_req.refresh_from_db()
        self.assertEqual(reset_req.request_status, AgentPasswordResetRequest.Status.APPROVED)
        self.assertEqual(reset_req.reviewed_by, self.admin)
        self.assertIsNotNone(reset_req.reset_token)
        self.assertIsNotNone(reset_req.temp_password_hash)

        # Agent must change password
        self.existing_agent.refresh_from_db()
        self.assertTrue(self.existing_agent.must_change_password)

        # Notification sent to agent
        agent_notif = Notification.objects.filter(
            user=self.existing_agent,
            title__icontains="Password Reset Approved"
        ).first()
        self.assertIsNotNone(agent_notif)

    def test_23_prevent_duplicate_approval_or_rejection(self):
        """Cannot re-approve an already approved or rejected reset request."""
        reset_req = AgentPasswordResetRequest.objects.create(
            agent=self.existing_agent,
            request_status=AgentPasswordResetRequest.Status.APPROVED
        )

        self.client.force_authenticate(user=self.admin)
        url = f"/api/admin/agent-password-requests/{reset_req.id}/approve/"
        response = self.client.post(url, {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cannot be approved", response.data['message'])

    def test_24_admin_rejects_password_reset_request(self):
        """Admin rejects reset request; status becomes REJECTED and agent is notified."""
        reset_req = AgentPasswordResetRequest.objects.create(
            agent=self.existing_agent,
            request_status=AgentPasswordResetRequest.Status.PENDING
        )

        self.client.force_authenticate(user=self.admin)
        url = f"/api/admin/agent-password-requests/{reset_req.id}/reject/"
        payload = {"rejection_reason": "Suspicious request origin IP address."}
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        reset_req.refresh_from_db()
        self.assertEqual(reset_req.request_status, AgentPasswordResetRequest.Status.REJECTED)
        self.assertEqual(reset_req.rejection_reason, "Suspicious request origin IP address.")

        # Notification sent to agent
        agent_notif = Notification.objects.filter(
            user=self.existing_agent,
            title__icontains="Rejected"
        ).first()
        self.assertIsNotNone(agent_notif)

    def test_25_agent_completes_password_reset_with_reset_token(self):
        """Agent changes password using the reset_token; request marked COMPLETED and is_used=True."""
        token_str = "a1b2c3d4e5f678901234567890abcdef"
        reset_req = AgentPasswordResetRequest.objects.create(
            agent=self.existing_agent,
            request_status=AgentPasswordResetRequest.Status.APPROVED,
            reset_token=token_str,
            is_used=False
        )

        url = "/api/agent/change-password/"
        payload = {
            "reset_token": token_str,
            "new_password": "NewStrongAgentPassword2026#",
            "confirm_password": "NewStrongAgentPassword2026#"
        }
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        reset_req.refresh_from_db()
        self.assertTrue(reset_req.is_used)
        self.assertEqual(reset_req.request_status, AgentPasswordResetRequest.Status.COMPLETED)
        self.assertIsNotNone(reset_req.reset_completed_at)

        # Agent can now log in normally with new password
        login_res = self.client.post("/api/agent/login/", {
            "username_or_phone": self.existing_agent.username,
            "password": "NewStrongAgentPassword2026#"
        }, format='json')
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        self.assertFalse(login_res.data['requires_password_change'])

    # ------------------------------------------------------------------------
    # 6. Agent Logout & Session Revocation Tests
    # ------------------------------------------------------------------------

    def test_26_agent_logout_blacklists_token_and_revokes_session(self):
        """Agent logs out with refresh token; token is blacklisted and session revoked."""
        self.existing_agent.must_change_password = False
        self.existing_agent.is_first_login = False
        self.existing_agent.save()

        # Login to obtain tokens and session
        login_res = self.client.post("/api/agent/login/", {
            "username_or_phone": self.existing_agent.username,
            "password": "InitialPass123#"
        }, format='json')
        refresh_token = login_res.data['refresh_token']

        # Logout
        url = "/api/agent/logout/"
        logout_res = self.client.post(url, {"refresh_token": refresh_token}, format='json')
        self.assertEqual(logout_res.status_code, status.HTTP_200_OK)
        self.assertTrue(logout_res.data['success'])

        # Verify session is revoked
        sessions = AgentSession.objects.filter(agent=self.existing_agent)
        for s in sessions:
            self.assertTrue(s.is_revoked)

        # Verify refresh token cannot be refreshed
        refresh_url = "/api/auth/token/refresh/"
        refresh_attempt = self.client.post(refresh_url, {"refresh": refresh_token}, format='json')
        self.assertEqual(refresh_attempt.status_code, status.HTTP_401_UNAUTHORIZED)

