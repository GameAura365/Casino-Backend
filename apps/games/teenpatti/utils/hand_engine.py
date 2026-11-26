"""
Teen Patti Hand Ranking & Cryptographic Deck Engine.
Implements all 6 official Teen Patti hand rankings and tie-break rules.
"""
import secrets
from typing import List, Tuple, Dict
from ..constants import HandRank

SUITS = ['spades', 'hearts', 'diamonds', 'clubs']
SUIT_SYMBOLS = {'spades': '♠', 'hearts': '♥', 'diamonds': '♦', 'clubs': '♣'}
RANKS = [
    ('2', 2), ('3', 3), ('4', 4), ('5', 5), ('6', 6),
    ('7', 7), ('8', 8), ('9', 9), ('10', 10),
    ('J', 11), ('Q', 12), ('K', 13), ('A', 14),
]

_SYSTEM_RNG = secrets.SystemRandom()


def generate_shuffled_deck() -> List[Dict]:
    """Generates a 52-card deck and shuffles it cryptographically."""
    deck = [
        {
            'rank': r_label,
            'value': r_val,
            'suit': suit,
            'symbol': SUIT_SYMBOLS[suit],
        }
        for suit in SUITS
        for r_label, r_val in RANKS
    ]
    _SYSTEM_RNG.shuffle(deck)
    return deck


def _is_sequence(values_desc: List[int]) -> Tuple[bool, int]:
    """
    Checks if 3 sorted descending values form a sequence.
    Special Teen Patti rule: A-K-Q (14,13,12) is highest; A-2-3 (14,3,2) is 2nd highest.
    Returns (is_seq, sequence_strength_score).
    """
    if values_desc == [14, 13, 12]:
        return True, 14
    if values_desc == [14, 3, 2]:
        return True, 13  # A-2-3 beats K-Q-J (12) in Teen Patti
    if values_desc[0] - values_desc[1] == 1 and values_desc[1] - values_desc[2] == 1:
        # Normal sequence: strength 2..12 (e.g. K-Q-J = 12, 4-3-2 = 2)
        return True, values_desc[0] - 1
    return False, 0


def evaluate_hand(cards: List[Dict]) -> Tuple[int, Tuple[int, ...], str]:
    """
    Evaluates a 3-card Teen Patti hand.
    Returns: (HandRank int, tie_breaker tuple descending, human-readable label)
    """
    if len(cards) != 3:
        raise ValueError("A Teen Patti hand must contain exactly 3 cards.")

    values = sorted([int(c['value']) for c in cards], reverse=True)
    suits = [c['suit'] for c in cards]
    is_flush = len(set(suits)) == 1
    is_seq, seq_score = _is_sequence(values)

    # 1. Trail / Trio (3 of a kind)
    if len(set(values)) == 1:
        return HandRank.TRAIL, (values[0],), f"Trail ({cards[0]['rank']})"

    # 2. Pure Sequence (Straight Flush)
    if is_flush and is_seq:
        return HandRank.PURE_SEQUENCE, (seq_score,), f"Pure Sequence"

    # 3. Sequence (Straight)
    if is_seq:
        return HandRank.SEQUENCE, (seq_score,), f"Sequence"

    # 4. Color (Flush)
    if is_flush:
        return HandRank.COLOR, tuple(values), f"Color"

    # 5. Pair
    if len(set(values)) == 2:
        if values[0] == values[1]:
            pair_val, kicker = values[0], values[2]
        else:
            pair_val, kicker = values[1], values[0]
        return HandRank.PAIR, (pair_val, kicker), f"Pair"

    # 6. High Card
    return HandRank.HIGH_CARD, tuple(values), f"High Card"


def compare_hands(cards_a: List[Dict], cards_b: List[Dict]) -> int:
    """
    Compares two 3-card hands.
    Returns 1 if hand A wins, -1 if hand B wins, 0 if exact tie.
    """
    rank_a, tie_a, _ = evaluate_hand(cards_a)
    rank_b, tie_b, _ = evaluate_hand(cards_b)

    if rank_a != rank_b:
        return 1 if rank_a > rank_b else -1
    if tie_a != tie_b:
        return 1 if tie_a > tie_b else -1
    return 0

