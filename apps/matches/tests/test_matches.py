"""
Matches Domain Unit Tests.
"""
from django.test import TestCase
from apps.matches.models import GameRoom
from apps.matches.repositories import RoomRepository
from apps.games.models import Game


class RoomRepositoryTestCase(TestCase):
    def setUp(self):
        self.game = Game.objects.create(title='Ludo Classic', slug='ludo-classic', min_players=2, max_players=4)
        self.room = GameRoom.objects.create(
            name='Table 1',
            room_code='GR-TEST01',
            game=self.game,
            min_players=2,
            max_players=4,
        )

    def test_get_by_code(self):
        found = RoomRepository.get_by_id_or_code('GR-TEST01')
        self.assertEqual(found.id, self.room.id)
