"""
Unit Tests for 13-Card Rummy Hand Validator & Deadwood Score Calculator.
"""
from django.test import SimpleTestCase
from apps.games.rummy.services.validator_service import RummyValidatorService


class RummyValidatorTests(SimpleTestCase):
    def test_pure_sequence_low_and_high_ace(self):
        self.assertTrue(RummyValidatorService.is_pure_sequence(['A_SPADES', '2_SPADES', '3_SPADES']))
        self.assertTrue(RummyValidatorService.is_pure_sequence(['Q_HEARTS', 'K_HEARTS', 'A_HEARTS']))
        # Wrap-around K-A-2 is invalid
        self.assertFalse(RummyValidatorService.is_pure_sequence(['K_CLUBS', 'A_CLUBS', '2_CLUBS']))
        # Printed joker cannot be in a pure sequence
        self.assertFalse(RummyValidatorService.is_pure_sequence(['4_DIAMONDS', 'JOKER', '6_DIAMONDS']))

    def test_impure_sequence_with_jokers(self):
        self.assertTrue(RummyValidatorService.is_impure_sequence(['4_DIAMONDS', 'JOKER', '6_DIAMONDS'], wild_rank='9'))
        # 9_CLUBS acts as wild joker
        self.assertTrue(RummyValidatorService.is_impure_sequence(['10_HEARTS', '9_CLUBS', 'Q_HEARTS'], wild_rank='9'))

    def test_set_validation(self):
        self.assertTrue(RummyValidatorService.is_set(['K_SPADES', 'K_HEARTS', 'K_CLUBS'], wild_rank='5'))
        self.assertTrue(RummyValidatorService.is_set(['7_SPADES', '7_HEARTS', 'JOKER', '7_DIAMONDS'], wild_rank='5'))
        # Duplicate suit in set is invalid
        self.assertFalse(RummyValidatorService.is_set(['K_SPADES', 'K_SPADES', 'K_CLUBS'], wild_rank='5'))

    def test_valid_13_card_declaration_with_groups_and_auto_partition(self):
        groups = [
            ['A_SPADES', '2_SPADES', '3_SPADES'],             # Pure sequence
            ['5_HEARTS', 'JOKER', '7_HEARTS', '8_HEARTS'],    # Impure sequence
            ['K_SPADES', 'K_HEARTS', 'K_DIAMONDS'],           # Set
            ['9_CLUBS', '9_SPADES', '9_HEARTS'],              # Set
        ]
        hand = [c for g in groups for c in g]
        res = RummyValidatorService.validate_declaration(hand, wild_joker_card='4_CLUBS', groups=groups)
        self.assertTrue(res['valid'])
        self.assertEqual(res['score'], 0)

        # Auto-partition without explicit groups
        res_auto = RummyValidatorService.validate_declaration(hand, wild_joker_card='4_CLUBS')
        self.assertTrue(res_auto['valid'])

    def test_missing_pure_sequence_fails_declaration(self):
        groups = [
            ['A_SPADES', 'JOKER', '3_SPADES'],                # Impure
            ['5_HEARTS', 'JOKER', '7_HEARTS', '8_HEARTS'],    # Impure
            ['K_SPADES', 'K_HEARTS', 'K_DIAMONDS'],
            ['9_CLUBS', '9_SPADES', '9_HEARTS'],
        ]
        hand = [c for g in groups for c in g]
        res = RummyValidatorService.validate_declaration(hand, wild_joker_card='4_CLUBS', groups=groups)
        self.assertFalse(res['valid'])
        self.assertIn('Pure Sequence', res['reason'])

    def test_deadwood_points_capped_at_80(self):
        high_hand = [
            'A_SPADES', 'K_SPADES', 'Q_SPADES', 'J_SPADES', '10_SPADES',
            'A_HEARTS', 'K_HEARTS', 'Q_HEARTS', 'J_HEARTS', '10_HEARTS',
            'A_CLUBS', 'K_CLUBS', 'Q_CLUBS',
        ]
        self.assertEqual(RummyValidatorService.calculate_hand_points(high_hand, '2_DIAMONDS'), 80)

