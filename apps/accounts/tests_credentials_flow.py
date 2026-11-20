"""
End-to-End Test Suite for Agent-Managed User Credentials System.
Validates:
1. Agent login & User creation with auto-generated temporary password (returned once, stored hashed).
2. User login with temporary password -> must_change_password=True flag.
3. MustChangePasswordGate blocks all protected APIs until password is changed.
4. User password change with validation (strong password, old != new) -> must_change_password=False.
5. Forgot password public API -> pending PasswordResetRequest + Notification for managing agent.
6. Agent views notifications, unread count, marks read.
7. Agent views pending requests, resets password -> new temporary password returned once, request completed.
8. User status toggle (activate/deactivate) -> deactivated user login blocked.
9. Cross-agent isolation (Agent B cannot access Agent A's users or reset requests).
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.accounts.models import PasswordResetRequest, UserProfile
from apps.agents.models import AgentProfile
from apps.notifications.models import Notification
from apps.wallets.services import WalletService

User = get_user_model()


class AgentManagedCredentialsSystemTests(TestCase):
    def setUp(self):
        self.client = APIClient()

        # Create Agent A
        self.agent_a = User.objects.create_user(
            username='agent_alpha',
            email='agent_alpha@example.com',
            phone='+919800000011',
            name='Agent Alpha',
            password='AgentAlpha@2026',
            role=User.Role.AGENT,
            is_active=True,
            is_verified=True
        )
        self.agent_a.must_change_password = False
        self.agent_a.save()
        self.agent_a_profile, _ = AgentProfile.objects.get_or_create(user=self.agent_a)
        self.agent_a_profile.can_manage_user_status = True
        self.agent_a_profile.status = AgentProfile.Status.ACTIVE
        self.agent_a_profile.commission_percentage = Decimal('10.00')
        self.agent_a_profile.save()
        WalletService.get_or_create_wallet(self.agent_a)

        # Create Agent B
        self.agent_b = User.objects.create_user(
            username='agent_beta',
            email='agent_beta@example.com',
            phone='+919800000022',
            name='Agent Beta',
            password='AgentBeta@2026',
            role=User.Role.AGENT,
            is_active=True,
            is_verified=True
        )
        self.agent_b.must_change_password = False
        self.agent_b.save()
        self.agent_b_profile, _ = AgentProfile.objects.get_or_create(user=self.agent_b)
        self.agent_b_profile.can_manage_user_status = True
        self.agent_b_profile.status = AgentProfile.Status.ACTIVE
        self.agent_b_profile.commission_percentage = Decimal('10.00')
        self.agent_b_profile.save()
        WalletService.get_or_create_wallet(self.agent_b)

    def test_complete_credentials_lifecycle(self):
        # ====================================================================
        # Step 1: Agent A Logs In
        # ====================================================================
        agent_login_res = self.client.post('/api/agent/login/', {
            'username_or_email': 'agent_alpha',
            'password': 'AgentAlpha@2026'
        }, format='json')
        self.assertEqual(agent_login_res.status_code, status.HTTP_200_OK)
        self.assertTrue(agent_login_res.data['success'])
        agent_token = agent_login_res.data['data']['tokens']['access']

        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {agent_token}')

        # ====================================================================
        # Step 2: Agent A Creates EndUser (No password provided -> auto-generated)
        # ====================================================================
        create_user_res = self.client.post('/api/agent/users/', {
            'name': 'Player One',
            'email': 'player1@example.com',
            'username': 'player_one',
            'phone': '+919876500001'
        }, format='json')
        self.assertEqual(create_user_res.status_code, status.HTTP_201_CREATED)
        self.assertTrue(create_user_res.data['success'])
        user_data = create_user_res.data['data']
        temp_password = user_data.get('temporary_password')
        self.assertIsNotNone(temp_password)
        self.assertGreater(len(temp_password), 8)

        # Verify DB: User created, password hashed, must_change_password=True, linked to Agent A
        user_obj = User.objects.get(username='player_one')
        self.assertTrue(user_obj.check_password(temp_password))
        self.assertNotEqual(user_obj.password, temp_password)  # Stored hashed
        self.assertTrue(user_obj.must_change_password)
        self.assertEqual(user_obj.user_profile.agent, self.agent_a)

        # Clear credentials for user testing
        self.client.credentials()

        # ====================================================================
        # Step 3: User Logs In with Temporary Password
        # ====================================================================
        user_login_res = self.client.post('/api/user/login/', {
            'identifier': 'player_one',
            'password': temp_password
        }, format='json')
        self.assertEqual(user_login_res.status_code, status.HTTP_200_OK)
        self.assertTrue(user_login_res.data['success'])
        self.assertTrue(user_login_res.data['must_change_password'])
        user_token = user_login_res.data['data']['tokens']['access']

        # User is now authenticated with temporary credentials
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {user_token}')

        # ====================================================================
        # Step 4: MustChangePasswordGate Blocks Protected Endpoints
        # ====================================================================
        profile_res = self.client.get('/api/accounts/profile/')
        self.assertEqual(profile_res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("Password change required", profile_res.data['detail'])

        # ====================================================================
        # Step 5: User Changes Password (old/temp + new + confirm)
        # ====================================================================
        # 5.1 Test validation: new password equals old password fails
        bad_change = self.client.post('/api/user/change-password/', {
            'old_password': temp_password,
            'new_password': temp_password,
            'confirm_password': temp_password
        }, format='json')
        self.assertEqual(bad_change.status_code, status.HTTP_400_BAD_REQUEST)

        # 5.2 Test successful password change
        new_permanent_pwd = 'PermanentPass@2026'
        change_res = self.client.post('/api/user/change-password/', {
            'old_password': temp_password,
            'new_password': new_permanent_pwd,
            'confirm_password': new_permanent_pwd
        }, format='json')
        self.assertEqual(change_res.status_code, status.HTTP_200_OK)
        self.assertTrue(change_res.data['success'])
        self.assertFalse(change_res.data['data']['must_change_password'])

        # Verify DB state
        user_obj.refresh_from_db()
        self.assertFalse(user_obj.must_change_password)
        self.assertTrue(user_obj.check_password(new_permanent_pwd))

        # Now protected endpoint is accessible!
        profile_res_after = self.client.get('/api/accounts/profile/')
        self.assertEqual(profile_res_after.status_code, status.HTTP_200_OK)

        # Clear credentials
        self.client.credentials()

        # ====================================================================
        # Step 6: User Normal Login with New Permanent Password
        # ====================================================================
        normal_login = self.client.post('/api/user/login/', {
            'identifier': 'player1@example.com',
            'password': new_permanent_pwd
        }, format='json')
        self.assertEqual(normal_login.status_code, status.HTTP_200_OK)
        self.assertFalse(normal_login.data['must_change_password'])

        # ====================================================================
        # Step 7: Forgot Password Public API
        # ====================================================================
        forgot_res = self.client.post('/api/user/forgot-password/', {
            'identifier': 'player_one'
        }, format='json')
        self.assertEqual(forgot_res.status_code, status.HTTP_200_OK)
        self.assertTrue(forgot_res.data['success'])

        # Verify PasswordResetRequest and Notification created for Agent A
        reset_req = PasswordResetRequest.objects.filter(user=user_obj, status=PasswordResetRequest.Status.PENDING).first()
        self.assertIsNotNone(reset_req)
        self.assertEqual(reset_req.agent, self.agent_a)

        agent_notif = Notification.objects.filter(user=self.agent_a, data__reference_id=str(reset_req.id)).first()
        self.assertIsNotNone(agent_notif)

        # ====================================================================
        # Step 8: Agent Panel: Notifications & Password Requests
        # ====================================================================
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {agent_token}')

        # 8.1 Notifications list & unread count
        unread_res = self.client.get('/api/agent/notifications/unread-count/')
        self.assertEqual(unread_res.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(unread_res.data['data']['unread_count'], 1)

        notif_list_res = self.client.get('/api/agent/notifications/')
        self.assertEqual(notif_list_res.status_code, status.HTTP_200_OK)

        # 8.2 Mark notification read
        mark_read_res = self.client.patch(f'/api/agent/notifications/{agent_notif.id}/read/')
        self.assertEqual(mark_read_res.status_code, status.HTTP_200_OK)

        # 8.3 Agent lists pending password reset requests
        req_list_res = self.client.get('/api/agent/password-requests/?status=pending')
        self.assertEqual(req_list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(req_list_res.data['data']['count'], 1)

        # 8.4 Agent generates new temporary password for user
        reset_action_res = self.client.post(f'/api/agent/password-requests/{reset_req.id}/reset/')
        self.assertEqual(reset_action_res.status_code, status.HTTP_200_OK)
        self.assertTrue(reset_action_res.data['success'])
        new_temp_pwd = reset_action_res.data['data']['temporary_password']
        self.assertIsNotNone(new_temp_pwd)

        # Verify DB state: request marked completed, user must_change_password=True
        reset_req.refresh_from_db()
        self.assertEqual(reset_req.status, PasswordResetRequest.Status.COMPLETED)
        user_obj.refresh_from_db()
        self.assertTrue(user_obj.must_change_password)
        self.assertTrue(user_obj.check_password(new_temp_pwd))

        # ====================================================================
        # Step 9: User Status Toggle (Deactivate / Activate)
        # ====================================================================
        # Deactivate user
        deactivate_res = self.client.patch(f'/api/agent/users/{user_obj.id}/status/', {
            'is_active': False,
            'reason': 'Suspicious gameplay pattern'
        }, format='json')
        self.assertEqual(deactivate_res.status_code, status.HTTP_200_OK)
        user_obj.refresh_from_db()
        self.assertFalse(user_obj.is_active)

        # Attempt login while deactivated -> blocked!
        self.client.credentials()
        blocked_login = self.client.post('/api/user/login/', {
            'identifier': 'player_one',
            'password': new_temp_pwd
        }, format='json')
        self.assertIn(blocked_login.status_code, [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN])
        self.assertFalse(blocked_login.data['success'])

        # Re-activate user
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {agent_token}')
        reactivate_res = self.client.patch(f'/api/agent/users/{user_obj.id}/status/', {
            'is_active': True,
            'reason': 'Account restored'
        }, format='json')
        self.assertEqual(reactivate_res.status_code, status.HTTP_200_OK)
        user_obj.refresh_from_db()
        self.assertTrue(user_obj.is_active)

        # ====================================================================
        # Step 10: Cross-Agent Isolation Security Check
        # ====================================================================
        # Login as Agent B
        agent_b_login = self.client.post('/api/agent/login/', {
            'username_or_email': 'agent_beta',
            'password': 'AgentBeta@2026'
        }, format='json')
        agent_b_token = agent_b_login.data['data']['tokens']['access']
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {agent_b_token}')

        # Agent B lists users -> Agent A's user MUST NOT appear
        agent_b_users = self.client.get('/api/agent/users/')
        self.assertEqual(agent_b_users.status_code, status.HTTP_200_OK)
        self.assertEqual(agent_b_users.data['data']['count'], 0)

        # Agent B cannot toggle Agent A's user status -> 403 Forbidden
        agent_b_toggle = self.client.patch(f'/api/agent/users/{user_obj.id}/status/', {
            'is_active': False
        }, format='json')
        self.assertEqual(agent_b_toggle.status_code, status.HTTP_403_FORBIDDEN)

        # Agent B cannot reset Agent A's user request -> 404 Not Found
        agent_b_reset = self.client.post(f'/api/agent/password-requests/{reset_req.id}/reset/')
        self.assertEqual(agent_b_reset.status_code, status.HTTP_404_NOT_FOUND)
