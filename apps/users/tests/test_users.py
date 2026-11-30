"""
Unit and Integration tests for Users domain.
"""
from django.test import TestCase
from apps.users.models import User
from apps.users.repositories import UserRepository
from apps.users.services import AuthService
from core.exceptions import ValidationException


class UserRepositoryTestCase(TestCase):
    """Test suite for UserRepository."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='fresh_testplayer',
            email='freshtestplayer@example.com',
            phone='9988776655',
            password='TestPassword123!',
            name='Test Player',
            role='USER',
        )

    def test_get_by_username(self):
        fetched = UserRepository.get_by_username('fresh_testplayer')
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.phone, '9988776655')

    def test_get_by_phone(self):
        fetched = UserRepository.get_by_phone('9988776655')
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.username, 'fresh_testplayer')

    def test_toggle_active_status(self):
        user = UserRepository.toggle_active_status(self.user.id)
        self.assertFalse(user.is_active)
        user = UserRepository.toggle_active_status(self.user.id)
        self.assertTrue(user.is_active)


class AuthServiceSecurityTests(TestCase):
    """Ensure seamless token generation honours role and active status."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='auth_service_player',
            email='auth_service_player@example.com',
            phone='9900000010',
            password='ServicePass@123',
            name='Service Player',
            role=User.Role.USER,
        )

    def test_seamless_token_rejects_wrong_role(self):
        with self.assertRaises(ValidationException):
            AuthService.generate_seamless_token(self.user.username, expected_role=User.Role.AGENT)

    def test_seamless_token_rejects_inactive_user(self):
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        with self.assertRaises(ValidationException):
            AuthService.generate_seamless_token(self.user.username, expected_role=User.Role.USER)
