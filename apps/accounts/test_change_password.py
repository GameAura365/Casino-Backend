from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

User = get_user_model()


class AgentAndAdminChangePasswordTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username='pwd_admin',
            email='pwd_admin@test.local',
            phone='9444444441',
            name='Pwd Admin',
            password='OldAdminPass123!',
            role=User.Role.ADMIN,
        )
        self.agent = User.objects.create_user(
            username='pwd_agent',
            email='pwd_agent@test.local',
            phone='9444444442',
            name='Pwd Agent',
            password='OldAgentPass123!',
            role=User.Role.AGENT,
        )

    def test_admin_change_password(self):
        # Non-admin rejected
        self.client.force_authenticate(user=self.agent)
        forbidden = self.client.post(
            '/api/admin/change-password/',
            {'old_password': 'OldAgentPass123!', 'new_password': 'NewAgentPass123!'},
            format='json',
        )
        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)

        # Wrong current password rejected
        self.client.force_authenticate(user=self.admin)
        wrong = self.client.post(
            '/api/admin/change-password/',
            {'old_password': 'WrongPassword!', 'new_password': 'NewAdminPass123!'},
            format='json',
        )
        self.assertEqual(wrong.status_code, status.HTTP_400_BAD_REQUEST)

        # Valid change succeeds and updates DB password
        ok = self.client.post(
            '/api/admin/change-password/',
            {'old_password': 'OldAdminPass123!', 'new_password': 'NewAdminPass123!'},
            format='json',
        )
        self.assertEqual(ok.status_code, status.HTTP_200_OK)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password('NewAdminPass123!'))

    def test_agent_change_password(self):
        self.client.force_authenticate(user=self.agent)
        ok = self.client.post(
            '/api/agent/change-password/',
            {'old_password': 'OldAgentPass123!', 'new_password': 'NewAgentPass123!'},
            format='json',
        )
        self.assertEqual(ok.status_code, status.HTTP_200_OK)
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.check_password('NewAgentPass123!'))

