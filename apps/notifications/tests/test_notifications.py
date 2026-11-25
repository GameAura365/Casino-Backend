"""
Notification Unit Tests.
"""
from django.test import TestCase
from django.contrib.auth import get_user_model
from apps.notifications.models import Notification
from apps.notifications.repositories import NotificationRepository

User = get_user_model()


class NotificationRepositoryTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='notifuser',
            email='notifuser@example.com',
            phone='9000000001',
            password='Password123!'
        )

    def test_unread_count(self):
        Notification.objects.create(user=self.user, title='Test Alert', message='Hello test')
        count = NotificationRepository.get_unread_count(self.user)
        self.assertEqual(count, 1)
