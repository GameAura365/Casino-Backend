"""
Games Domain Unit Tests.
"""
from decimal import Decimal
from django.test import TestCase
from apps.games.models import Game
from apps.games.repositories import GameRepository


class GameRepositoryTestCase(TestCase):
    def setUp(self):
        self.game = Game.objects.create(
            title='Ludo Master',
            slug='ludo-master',
            game_type='LUDO',
            min_entry_coins=Decimal('20.00'),
            max_entry_coins=Decimal('2000.00'),
        )

    def test_get_by_slug(self):
        found = GameRepository.get_by_id_or_slug('ludo-master')
        self.assertEqual(found.id, self.game.id)

