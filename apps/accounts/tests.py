"""Focused regression tests for account authentication security fixes."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

User = get_user_model()


class AccountSecurityTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_user_login_rejects_agent_account(self):
        User.objects.create_user(
            username='security_agent',
            email='security_agent@example.com',
            phone='9900000001',
            password='AgentPass@123',
            role=User.Role.AGENT,
        )
        response = self.client.post('/api/user/login/', {
            'identifier': 'security_agent',
            'password': 'AgentPass@123',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_seamless_token_rejects_anonymous_request(self):
        response = self.client.post('/api/user/seamless-token/', {
            'username': 'any_player',
        }, format='json')
        self.assertIn(response.status_code, (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        ))

    def test_seamless_token_cannot_target_another_account(self):
        user = User.objects.create_user(
            username='security_player',
            email='security_player@example.com',
            phone='9900000002',
            password='PlayerPass@123',
            role=User.Role.USER,
        )
        other = User.objects.create_user(
            username='security_other',
            email='security_other@example.com',
            phone='9900000003',
            password='OtherPass@123',
            role=User.Role.USER,
        )
        self.client.force_authenticate(user=user)
        response = self.client.post('/api/user/seamless-token/', {
            'username': other.username,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_password_gate_returns_detail_on_profile(self):
        user = User.objects.create_user(
            username='security_temp_player',
            email='security_temp_player@example.com',
            phone='9900000004',
            password='TempPass@123',
            role=User.Role.USER,
            must_change_password=True,
        )
        self.client.force_authenticate(user=user)
        response = self.client.get('/api/accounts/profile/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn('Password change required', response.data['detail'])
