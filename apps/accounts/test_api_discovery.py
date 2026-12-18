"""Tests for API discovery, section root indexes, and login route helpers."""
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from config.api_discovery import API_SECTIONS


class ApiDiscoveryRoutesTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_root_and_version_indexes_return_200_json(self):
        for path in ('/', '/api/', '/api/health/', '/api/docs/', '/api/endpoints/', '/api/v1/', '/api/v2/'):
            res = self.client.get(path)
            self.assertEqual(res.status_code, status.HTTP_200_OK, f'Expected 200 for {path}')

        api_payload = self.client.get('/api/').json()
        self.assertIn('login_endpoints', api_payload)
        self.assertIn('sections', api_payload)

    def test_section_roots_do_not_404(self):
        for section in API_SECTIONS:
            res = self.client.get(f'/api/{section}/')
            self.assertEqual(res.status_code, status.HTTP_200_OK, f'Expected 200 for /api/{section}/')
            body = res.json()
            self.assertEqual(body['section'], section)
            self.assertTrue(body['endpoints'])

    def test_login_guide_and_noslash_login_routes(self):
        get_guide = self.client.get('/api/login/')
        self.assertEqual(get_guide.status_code, status.HTTP_200_OK)
        self.assertIn('login_endpoints', get_guide.json())

        post_guide = self.client.post('/api/login/', {}, format='json')
        self.assertEqual(post_guide.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('login_endpoints', post_guide.json())

        for login_path in (
            '/api/user/login',
            '/api/user/login/',
            '/api/users/login',
            '/api/auth/login',
            '/api/admin/login',
            '/api/admin/login/',
            '/api/agent/login',
            '/api/agent/login/',
            '/api/casino-manager/login',
            '/api/casino-manager/login/',
        ):
            res = self.client.post(login_path, {}, format='json')
            self.assertNotIn(
                res.status_code,
                (status.HTTP_404_NOT_FOUND, status.HTTP_405_METHOD_NOT_ALLOWED),
                f'Unexpected {res.status_code} for POST {login_path}',
            )

    def test_existing_real_endpoints_are_not_shadowed(self):
        self.assertEqual(self.client.get('/api/games/').status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get('/api/sports/events/').status_code, status.HTTP_200_OK)
        for protected in (
            '/api/wallets/balance/',
            '/api/user/profile/',
            '/api/admin/users/',
            '/api/agent/profile/',
            '/api/casino-manager/games/',
            '/api/v1/dragon-tiger/rooms/',
            '/api/rooms/',
            '/api/notifications/',
        ):
            res = self.client.get(protected)
            self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED, f'Expected 401 for {protected}')

