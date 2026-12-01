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
