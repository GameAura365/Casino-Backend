"""
Comprehensive tests for Admin Game Management Module:
1. Game model constraints, auto-slugging, and domain validation.
2. GameManagementService business operations.
3. Role-based API access: Admin allowed; Agents and Players strictly forbidden (403).
4. Entry coin limit configuration & validation.
5. Rules & supported player counts configuration & validation.
6. Public player catalog endpoints.
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from .models import Game
from .services import GameManagementService

User = get_user_model()


class GameModelAndValidationTests(TestCase):
    """
    Unit tests for Game model defaults, constraints, auto-slugging, and clean() validations.
    """

    def test_create_game_with_defaults(self):
        """Verifies default values and constraints when creating a game."""
        game = Game.objects.create(
            title="Classic Ludo",
            game_type=Game.GameType.LUDO,
            description="Four-token classic board game"
        )
        self.assertEqual(game.slug, "classic-ludo")
        self.assertEqual(game.min_entry_coins, Decimal('10.00'))
        self.assertEqual(game.max_entry_coins, Decimal('5000.00'))
        self.assertEqual(game.platform_fee_percent, Decimal('5.00'))
        self.assertEqual(game.min_players, 2)
        self.assertEqual(game.max_players, 4)
        self.assertEqual(game.supported_player_counts, [2, 4])
        self.assertTrue(game.is_active)
        self.assertEqual(game.status, Game.Status.ACTIVE)
        self.assertTrue(game.is_playable)

    def test_auto_slug_resolves_collisions(self):
        """Slug generator appends incremental suffix if slug collides."""
        g1 = Game.objects.create(title="Teen Patti Pro 2026")
        g2 = Game.objects.create(title="Teen Patti Pro 2027", slug="teen-patti-pro-2026")
        self.assertEqual(g1.slug, "teen-patti-pro-2026")
        self.assertEqual(g2.slug, "teen-patti-pro-2026-1")

    def test_min_entry_coins_must_be_positive(self):
        """Database constraint and clean() enforce min_entry_coins > 0."""
        game = Game(
            title="Free Game",
            min_entry_coins=Decimal('0.00')
        )
        with self.assertRaises(ValidationError):
            game.full_clean()

    def test_max_entry_cannot_be_less_than_min_entry(self):
        """max_entry_coins < min_entry_coins raises ValidationError."""
        game = Game(
            title="Inverted Limits Game",
            min_entry_coins=Decimal('100.00'),
            max_entry_coins=Decimal('50.00')
        )
        with self.assertRaises(ValidationError):
            game.full_clean()

    def test_platform_fee_percent_range_validation(self):
        """Platform fee must be between 0.00% and 100.00%."""
        game_negative = Game(title="Negative Fee", platform_fee_percent=Decimal('-1.00'))
        with self.assertRaises(ValidationError):
            game_negative.full_clean()

        game_excess = Game(title="Excess Fee", platform_fee_percent=Decimal('105.00'))
        with self.assertRaises(ValidationError):
            game_excess.full_clean()

    def test_min_players_must_be_at_least_two(self):
        """Single-player configuration rejected for multiplayer games."""
        game = Game(title="Solo Game", min_players=1)
        with self.assertRaises(ValidationError):
            game.full_clean()

    def test_max_players_gte_min_players(self):
        """max_players < min_players raises ValidationError."""
        game = Game(title="Invalid Players", min_players=4, max_players=2)
        with self.assertRaises(ValidationError):
            game.full_clean()

    def test_supported_player_counts_validation(self):
        """Player counts outside [min_players, max_players] rejected."""
        game = Game(
            title="Ludo Six",
            min_players=2,
            max_players=4,
            supported_player_counts=[2, 4, 8]  # 8 exceeds max_players 4!
        )
        with self.assertRaises(ValidationError):
            game.full_clean()


class GameManagementServiceTests(TestCase):
    """
    Unit tests for GameManagementService business operations.
    """

    def setUp(self):
        self.ludo = Game.objects.create(
            title="Ludo Premier",
            game_type=Game.GameType.LUDO,
            min_entry_coins=Decimal('10.00'),
            max_entry_coins=Decimal('2000.00'),
            status=Game.Status.ACTIVE
        )
        self.rummy = Game.objects.create(
            title="Points Rummy",
            game_type=Game.GameType.RUMMY,
            min_entry_coins=Decimal('25.00'),
            max_entry_coins=Decimal('10000.00'),
            status=Game.Status.MAINTENANCE
        )
        self.poker = Game.objects.create(
            title="Texas Holdem",
            game_type=Game.GameType.POKER,
            is_active=False,
            status=Game.Status.INACTIVE
        )

    def test_get_all_games_and_filtering(self):
        """5. View all games with filters (Admin service)."""
        all_games = GameManagementService.get_all_games()
        self.assertEqual(all_games.count(), 3)

        ludo_games = GameManagementService.get_all_games(game_type='LUDO')
        self.assertEqual(ludo_games.count(), 1)
        self.assertEqual(ludo_games.first(), self.ludo)

        active_games = GameManagementService.get_all_games(is_active=True)
        self.assertEqual(active_games.count(), 2)

        searched = GameManagementService.get_all_games(search_query='Holdem')
        self.assertEqual(searched.count(), 1)
        self.assertEqual(searched.first(), self.poker)

    def test_get_active_games_filters_playable_only(self):
        """Player lobby view only returns active & playable games."""
        playable = GameManagementService.get_active_games()
        self.assertEqual(playable.count(), 1)
        self.assertEqual(playable.first(), self.ludo)

    def test_select_game_by_id_and_slug(self):
        """1. Select game by integer ID or string slug."""
        by_id = GameManagementService.get_game_by_id_or_slug(self.ludo.id)
        self.assertEqual(by_id, self.ludo)

        by_slug = GameManagementService.get_game_by_id_or_slug("ludo-premier")
        self.assertEqual(by_slug, self.ludo)

    def test_select_nonexistent_game_raises_validation_error(self):
        """Selecting unknown game raises ValidationError."""
        with self.assertRaises(ValidationError):
            GameManagementService.get_game_by_id_or_slug(99999)

        with self.assertRaises(ValidationError):
            GameManagementService.get_game_by_id_or_slug("nonexistent-game")

    def test_configure_entry_limits_service(self):
        """6. Configure game entry coin limits."""
        updated = GameManagementService.configure_entry_limits(
            game=self.ludo,
            min_entry_coins=Decimal('50.00'),
            max_entry_coins=Decimal('15000.00'),
            platform_fee_percent=Decimal('8.50'),
            preset_entry_stakes=[50, 100, 500, 1000, 5000]
        )
        self.ludo.refresh_from_db()
        self.assertEqual(self.ludo.min_entry_coins, Decimal('50.00'))
        self.assertEqual(self.ludo.max_entry_coins, Decimal('15000.00'))
        self.assertEqual(self.ludo.platform_fee_percent, Decimal('8.50'))
        self.assertIn(50.0, self.ludo.preset_entry_stakes)

    def test_configure_entry_limits_invalid_stake_range_fails(self):
        """Presets outside limits fail validation."""
        with self.assertRaises(ValidationError):
            GameManagementService.configure_entry_limits(
                game=self.ludo,
                min_entry_coins=Decimal('50.00'),
                max_entry_coins=Decimal('1000.00'),
                preset_entry_stakes=[20, 50, 100]  # 20 is below min 50!
            )

    def test_configure_rules_and_players_service(self):
        """7. Configure game rules and supported player counts."""
        updated = GameManagementService.configure_rules_and_players(
            game=self.ludo,
            min_players=2,
            max_players=6,
            supported_player_counts=[2, 4, 6],
            rules_text="Roll 6 to open token. First to home wins.",
            rules_config={"dice_count": 1, "turn_timeout_seconds": 15}
        )
        self.ludo.refresh_from_db()
        self.assertEqual(self.ludo.min_players, 2)
        self.assertEqual(self.ludo.max_players, 6)
        self.assertEqual(self.ludo.supported_player_counts, [2, 4, 6])
        self.assertEqual(self.ludo.rules_config["turn_timeout_seconds"], 15)

    def test_toggle_game_status_service(self):
        """Toggle status between ACTIVE, MAINTENANCE, and INACTIVE."""
        GameManagementService.toggle_game_status(self.ludo, new_status="MAINTENANCE")
        self.ludo.refresh_from_db()
        self.assertEqual(self.ludo.status, Game.Status.MAINTENANCE)
        self.assertFalse(self.ludo.is_playable)


class AdminGameAPITests(APITestCase):
    """
    Integration tests for Admin Game Management REST APIs:
    - Only administrators can manage game configurations.
    - Agents and Players receive 403 Forbidden.
    """

    def setUp(self):
        # 1. Admin User
        self.admin = User.objects.create_user(
            username="game_admin",
            email="admin@gaming.com",
            phone="+919800000010",
            name="Super Admin",
            password="AdminPassword123!",
            role=User.Role.ADMIN
        )

        # 2. Agent User
        self.agent = User.objects.create_user(
            username="game_agent",
            email="agent@gaming.com",
            phone="+919800000020",
            name="Field Agent",
            password="AgentPassword123!",
            role=User.Role.AGENT
        )

        # 3. Regular Player
        self.player = User.objects.create_user(
            username="regular_player",
            email="player@gaming.com",
            phone="+919800000030",
            name="Regular Player",
            password="PlayerPassword123!",
            role=User.Role.USER
        )

        # Pre-seed a game
        self.game = Game.objects.create(
            title="Ludo King",
            game_type=Game.GameType.LUDO,
            min_entry_coins=Decimal('10.00'),
            max_entry_coins=Decimal('2000.00'),
            min_players=2,
            max_players=4,
            status=Game.Status.ACTIVE
        )

    # ========================================================================
    # Requirement 5: View All Games
    # ========================================================================

    def test_admin_can_view_all_games_api(self):
        """Admin can list all games with full configuration metadata."""
        self.client.force_authenticate(user=self.admin)
        url = reverse('games:admin-game-list-create')
        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertGreaterEqual(response.data['data']['count'], 1)

    # ========================================================================
    # Requirement 1: Select Game
    # ========================================================================

    def test_admin_can_select_game_by_id_or_slug_api(self):
        """Admin selects specific game to view configuration details."""
        self.client.force_authenticate(user=self.admin)
        # Select by ID
        url_id = reverse('games:admin-game-detail', kwargs={'game_id_or_slug': self.game.id})
        resp_id = self.client.get(url_id)
        self.assertEqual(resp_id.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_id.data['data']['title'], "Ludo King")

        # Select by Slug
        url_slug = reverse('games:admin-game-detail', kwargs={'game_id_or_slug': self.game.slug})
        resp_slug = self.client.get(url_slug)
        self.assertEqual(resp_slug.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_slug.data['data']['slug'], self.game.slug)

    # ========================================================================
    # Admin Create Game
    # ========================================================================

    def test_admin_can_create_game_api(self):
        """Admin creates a new game with entry limits and rules."""
        self.client.force_authenticate(user=self.admin)
        url = reverse('games:admin-game-list-create')
        payload = {
            "title": "Snakes and Ladders Extreme",
            "game_type": "SNAKES_LADDERS",
            "description": "Multiplayer board game with coins",
            "min_entry_coins": "25.00",
            "max_entry_coins": "10000.00",
            "platform_fee_percent": "6.00",
            "min_players": 2,
            "max_players": 4,
            "supported_player_counts": [2, 4],
            "rules_text": "First player to 100 wins the pot"
        }
        response = self.client.post(url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['title'], "Snakes and Ladders Extreme")
        self.assertEqual(response.data['data']['min_entry_coins'], "25.00")

    # ========================================================================
    # Requirement 6: Configure Game Entry Coin Limits
    # ========================================================================

    def test_admin_can_configure_game_entry_limits_api(self):
        """Admin configures min/max coins, commission, and preset stakes."""
        self.client.force_authenticate(user=self.admin)
        url = reverse('games:admin-game-configure-entry-limits', kwargs={'game_id_or_slug': self.game.id})
        payload = {
            "min_entry_coins": "50.00",
            "max_entry_coins": "25000.00",
            "platform_fee_percent": "7.50",
            "preset_entry_stakes": ["50.00", "100.00", "500.00", "1000.00"]
        }
        response = self.client.post(url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['min_entry_coins'], "50.00")
        self.assertEqual(response.data['data']['max_entry_coins'], "25000.00")
        self.assertEqual(response.data['data']['platform_fee_percent'], "7.50")

        self.game.refresh_from_db()
        self.assertEqual(self.game.min_entry_coins, Decimal('50.00'))

    def test_admin_configure_entry_limits_invalid_fails_400(self):
        """max_entry < min_entry returns 400 Bad Request."""
        self.client.force_authenticate(user=self.admin)
        url = reverse('games:admin-game-configure-entry-limits', kwargs={'game_id_or_slug': self.game.id})
        payload = {
            "min_entry_coins": "500.00",
            "max_entry_coins": "100.00"  # Invalid!
        }
        response = self.client.post(url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(response.data['success'])

    # ========================================================================
    # Requirement 7: Configure Game Rules and Supported Player Counts
    # ========================================================================

    def test_admin_can_configure_rules_and_player_counts_api(self):
        """Admin configures player counts, discrete supported counts, and rules."""
        self.client.force_authenticate(user=self.admin)
        url = reverse('games:admin-game-configure-rules', kwargs={'game_id_or_slug': self.game.id})
        payload = {
            "min_players": 2,
            "max_players": 6,
            "supported_player_counts": [2, 4, 6],
            "rules_text": "Updated official tournament rules",
            "rules_config": {"turn_timer_sec": 30, "auto_skip_limit": 3}
        }
        response = self.client.post(url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['success'])
        self.assertEqual(response.data['data']['max_players'], 6)
        self.assertEqual(response.data['data']['supported_player_counts'], [2, 4, 6])
        self.assertEqual(response.data['data']['rules_config']['turn_timer_sec'], 30)

        self.game.refresh_from_db()
        self.assertEqual(self.game.max_players, 6)

    def test_admin_can_toggle_game_status_api(self):
        """Admin toggles game operational status."""
        self.client.force_authenticate(user=self.admin)
        url = reverse('games:admin-game-toggle-status', kwargs={'game_id_or_slug': self.game.id})
        response = self.client.post(url, {"status": "MAINTENANCE"}, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['data']['status'], "MAINTENANCE")
        self.assertFalse(response.data['data']['is_playable'])

    # ========================================================================
    # Security: Agent and Player Access Control (403 Forbidden)
    # ========================================================================

    def test_agent_forbidden_from_admin_game_apis_403(self):
        """Agents cannot access or modify admin game configurations."""
        self.client.force_authenticate(user=self.agent)

        # Cannot view admin game list
        resp1 = self.client.get(reverse('games:admin-game-list-create'))
        self.assertEqual(resp1.status_code, status.HTTP_403_FORBIDDEN)

        # Cannot configure entry limits
        url_limits = reverse('games:admin-game-configure-entry-limits', kwargs={'game_id_or_slug': self.game.id})
        resp2 = self.client.post(url_limits, {"min_entry_coins": "100.00", "max_entry_coins": "1000.00"}, format='json')
        self.assertEqual(resp2.status_code, status.HTTP_403_FORBIDDEN)

        # Cannot configure rules
        url_rules = reverse('games:admin-game-configure-rules', kwargs={'game_id_or_slug': self.game.id})
        resp3 = self.client.post(url_rules, {"min_players": 2, "max_players": 4}, format='json')
        self.assertEqual(resp3.status_code, status.HTTP_403_FORBIDDEN)

    def test_player_forbidden_from_admin_game_apis_403(self):
        """Players cannot access or modify admin game configurations."""
        self.client.force_authenticate(user=self.player)

        # Cannot view admin list
        resp1 = self.client.get(reverse('games:admin-game-list-create'))
        self.assertEqual(resp1.status_code, status.HTTP_403_FORBIDDEN)

        # Cannot configure entry limits
        url_limits = reverse('games:admin-game-configure-entry-limits', kwargs={'game_id_or_slug': self.game.id})
        resp2 = self.client.post(url_limits, {"min_entry_coins": "100.00", "max_entry_coins": "1000.00"}, format='json')
        self.assertEqual(resp2.status_code, status.HTTP_403_FORBIDDEN)

    # ========================================================================
    # Public Player Catalog APIs
    # ========================================================================

    def test_public_user_can_view_active_games_and_select_playable_game(self):
        """Players can view active games and select a playable game."""
        url_list = reverse('games:game-list')
        resp_list = self.client.get(url_list)
        self.assertEqual(resp_list.status_code, status.HTTP_200_OK)
        self.assertTrue(resp_list.data['success'])

        url_detail = reverse('games:game-detail', kwargs={'game_id_or_slug': self.game.slug})
        resp_detail = self.client.get(url_detail)
        self.assertEqual(resp_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_detail.data['data']['title'], "Ludo King")

    def test_public_user_cannot_select_maintenance_game_503(self):
        """Selecting a game under maintenance returns 503 Service Unavailable."""
        self.game.status = Game.Status.MAINTENANCE
        self.game.save(update_fields=['status'])

        url_detail = reverse('games:game-detail', kwargs={'game_id_or_slug': self.game.slug})
        resp_detail = self.client.get(url_detail)
        self.assertEqual(resp_detail.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertFalse(resp_detail.data['success'])
