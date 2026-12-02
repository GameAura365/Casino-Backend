from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.accounts.models import UserProfile

User = get_user_model()


class UserSupportRequestTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.agent1 = User.objects.create_user(
            username='sup_agent1',
            email='sup_agent1@test.local',
            phone='9111111111',
            name='Agent One',
            password='Password123!',
            role=User.Role.AGENT,
        )
        self.agent2 = User.objects.create_user(
            username='sup_agent2',
            email='sup_agent2@test.local',
            phone='9222222222',
            name='Agent Two',
            password='Password123!',
            role=User.Role.AGENT,
        )
        self.player = User.objects.create_user(
            username='sup_player1',
            email='sup_player1@test.local',
            phone='9333333333',
            name='Rahul Sharma',
            password='Password123!',
            role=User.Role.USER,
        )
        UserProfile.objects.update_or_create(user=self.player, defaults={'agent': self.agent1})

    def test_user_submits_subject_and_agent_receives_and_resolves(self):
        # 1. User submits support request with name, mobile, subject
        self.client.force_authenticate(user=self.player)
        create_res = self.client.post(
            '/api/user/support-requests/',
            {
                'user_name': 'Rahul Sharma',
                'mobile_number': '9333333333',
                'subject': 'Withdrawal pending for 1 hour',
                'preferred_time': 'Immediate (Within 15 Mins)',
            },
            format='json',
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        ticket = create_res.json()['data']['ticket']
        self.assertEqual(ticket['userName'], 'Rahul Sharma')
        self.assertEqual(ticket['phone'], '9333333333')
        self.assertEqual(ticket['subject'], 'Withdrawal pending for 1 hour')
        self.assertEqual(ticket['status'], 'open')
        ticket_id = ticket['id']

        # 2. Managing agent sees the ticket with userName, phone, subject
        self.client.force_authenticate(user=self.agent1)
        list_res = self.client.get('/api/agent/support-requests/')
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        tickets = list_res.json()['data']['tickets']
        self.assertEqual(len(tickets), 1)
        self.assertEqual(tickets[0]['userName'], 'Rahul Sharma')
        self.assertEqual(tickets[0]['phone'], '9333333333')
        self.assertEqual(tickets[0]['subject'], 'Withdrawal pending for 1 hour')

        # 3. Unrelated agent cannot see or update the ticket
        self.client.force_authenticate(user=self.agent2)
        other_list = self.client.get('/api/agent/support-requests/')
        self.assertEqual(other_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(other_list.json()['data']['tickets']), 0)
        other_patch = self.client.patch(
            f'/api/agent/support-requests/{ticket_id}/status/',
            {'status': 'resolved'},
            format='json',
        )
        self.assertEqual(other_patch.status_code, status.HTTP_404_NOT_FOUND)

        # 4. Managing agent resolves the ticket
        self.client.force_authenticate(user=self.agent1)
        patch_res = self.client.patch(
            f'/api/agent/support-requests/{ticket_id}/status/',
            {'status': 'resolved', 'note': 'Called user and resolved'},
            format='json',
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.json()['data']['ticket']['status'], 'resolved')

    def test_user_validation_and_agent_to_admin_support_flow(self):
        # 1. Validation check on User -> Agent support request (short phone)
        self.client.force_authenticate(user=self.player)
        bad_phone = self.client.post(
            '/api/user/support-requests/',
            {'user_name': 'Rahul Sharma', 'mobile_number': '123', 'subject': 'Test'},
            format='json',
        )
        self.assertEqual(bad_phone.status_code, status.HTTP_400_BAD_REQUEST)

        # 2. Agent raises support request to Admin
        admin = User.objects.create_user(
            username='sup_admin',
            email='sup_admin@test.local',
            phone='9000000009',
            name='Super Admin',
            password='Password123!',
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(user=self.agent1)
        raise_res = self.client.post(
            '/api/agent/admin-support-requests/',
            {
                'agent_name': 'Agent One',
                'phone_number': '9111111111',
                'subject': 'Need urgent coin settlement check',
            },
            format='json',
        )
        self.assertEqual(raise_res.status_code, status.HTTP_201_CREATED)
        agt_ticket = raise_res.json()['data']['ticket']
        self.assertEqual(agt_ticket['agentName'], 'Agent One')
        self.assertEqual(agt_ticket['phone'], '9111111111')
        self.assertEqual(agt_ticket['subject'], 'Need urgent coin settlement check')
        self.assertEqual(agt_ticket['status'], 'Pending')

        # 3. Non-admin cannot access /api/admin/support-requests/
        forbidden = self.client.get('/api/admin/support-requests/')
        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)

        # 4. Admin views and resolves the agent support request
        self.client.force_authenticate(user=admin)
        admin_list = self.client.get('/api/admin/support-requests/')
        self.assertEqual(admin_list.status_code, status.HTTP_200_OK)
        items = admin_list.json()['data']['tickets']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['agentName'], 'Agent One')
        self.assertEqual(items[0]['phone'], '9111111111')
        self.assertEqual(items[0]['subject'], 'Need urgent coin settlement check')

        resolve_res = self.client.patch(
            f"/api/admin/support-requests/{agt_ticket['id']}/status/",
            {'status': 'Resolved'},
            format='json',
        )
        self.assertEqual(resolve_res.status_code, status.HTTP_200_OK)
        self.assertEqual(resolve_res.json()['data']['ticket']['status'], 'Resolved')
