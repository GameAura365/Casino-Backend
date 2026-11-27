"""
13-Card Indian Rummy Hand Validator & Deadwood Score Calculator.

Rules enforced:
- Hand must contain exactly 13 cards.
- At least 2 sequences are required.
- At least 1 of those sequences MUST be a Pure Sequence (3+ consecutive cards of the same suit, no jokers).
- Remaining groups must be valid Pure Sequences, Impure Sequences, or Sets (3-4 cards of same rank, distinct suits).
- Ace can form A-2-3 (low) or Q-K-A (high), but not K-A-2.
- Deadwood points are capped at 80; Jokers (printed & wild) are 0 points.
"""
from collections import Counter
from typing import Dict, List, Optional, Tuple
from apps.games.rummy.constants import (
    CARD_POINTS,
    HAND_SIZE,
    MAX_PENALTY_POINTS,
    PRINTED_JOKER_CODE,
    RANK_ORDER,
    RANKS,
    SUITS,
)


def parse_card(card: str) -> Tuple[str, Optional[str]]:
    """
    Parse canonical card code (e.g. 'A_SPADES', '10_HEARTS', 'JOKER').
    Returns (rank, suit) where suit is None for PRINTED_JOKER_CODE.
    """
    if not isinstance(card, str):
        raise ValueError(f"Invalid card format: {card!r}")
    code = card.strip().upper()
    if code == PRINTED_JOKER_CODE:
        return PRINTED_JOKER_CODE, None
    if '_' not in code:
        raise ValueError(f"Invalid card code '{card}'. Expected '<RANK>_<SUIT>' or 'JOKER'.")
    rank, suit = code.split('_', 1)
    if rank not in RANKS or suit not in SUITS:
        raise ValueError(f"Unknown card '{card}'.")
    return rank, suit


def get_wild_rank(wild_joker_card: str) -> Optional[str]:
    if not wild_joker_card:
        return None
    rank, _ = parse_card(wild_joker_card)
    if rank == PRINTED_JOKER_CODE:
        return 'A'
    return rank


def is_joker(card: str, wild_rank: Optional[str]) -> bool:
    rank, _ = parse_card(card)
    if rank == PRINTED_JOKER_CODE:
        return True
    return wild_rank is not None and rank == wild_rank


def card_points(card: str, wild_rank: Optional[str]) -> int:
    if is_joker(card, wild_rank):
        return 0
    rank, _ = parse_card(card)
    return CARD_POINTS.get(rank, 10)


class RummyValidatorService:
    """Validates Rummy sequences, sets, full 13-card declarations, and computes scores."""

    @staticmethod
    def is_pure_sequence(group: List[str]) -> bool:
        """
        True if group has >= 3 cards, no printed jokers, all same suit,
        and consecutive ranks (A-2-3 or ... or Q-K-A).
        Note: A wild-joker-rank card used in its natural suit & rank IS valid in a pure sequence.
        """
        if len(group) < 3 or len(group) > 13:
            return False
        parsed = [parse_card(c) for c in group]
        if any(rank == PRINTED_JOKER_CODE for rank, _ in parsed):
            return False

        suits = {suit for _, suit in parsed}
        if len(suits) != 1:
            return False

        ranks = [RANK_ORDER[rank] for rank, _ in parsed]
        if len(set(ranks)) != len(ranks):
            return False

        ranks_sorted = sorted(ranks)
        # Check standard consecutive (A=1)
        if all(ranks_sorted[i] + 1 == ranks_sorted[i + 1] for i in range(len(ranks_sorted) - 1)):
            return True

        # Check Ace-high consecutive (A=14, e.g., Q-K-A -> 12, 13, 14)
        if 1 in ranks:
            ace_high = sorted(14 if r == 1 else r for r in ranks)
            if all(ace_high[i] + 1 == ace_high[i + 1] for i in range(len(ace_high) - 1)):
                return True

        return False

    @classmethod
    def is_impure_sequence(cls, group: List[str], wild_rank: Optional[str]) -> bool:
        """True if group (len >= 3) can form a valid sequence using jokers as wildcards."""
        if len(group) < 3 or len(group) > 13:
            return False
        if cls.is_pure_sequence(group):
            return True

        naturals = []
        joker_count = 0
        for c in group:
            if is_joker(c, wild_rank):
                joker_count += 1
            else:
                naturals.append(parse_card(c))

        if not naturals:
            # All jokers of length >= 3 can act as a sequence only if >=1 natural or pure;
            # standard Rummy allows pure/impure with at least 1 natural card.
            return joker_count >= 3

        suits = {suit for _, suit in naturals}
        if len(suits) != 1:
            return False

        ranks = [RANK_ORDER[rank] for rank, _ in naturals]
        if len(set(ranks)) != len(ranks):
            return False

        total_len = len(group)
        # Try Ace=1 and Ace=14
        candidates = [sorted(ranks)]
        if 1 in ranks:
            candidates.append(sorted(14 if r == 1 else r for r in ranks))

        for seq in candidates:
            span = seq[-1] - seq[0] + 1
            if span <= total_len and seq[0] >= 1 and seq[-1] <= 14:
                needed_jokers = span - len(seq)
                if joker_count >= needed_jokers:
                    # Ensure sequence fits inside 1..14
                    if total_len <= 14:
                        return True
        return False

    @staticmethod
    def is_set(group: List[str], wild_rank: Optional[str]) -> bool:
        """True if group has 3 or 4 cards of the same rank and distinct suits (jokers allowed)."""
        if len(group) not in (3, 4):
            return False
        naturals = []
        for c in group:
            if not is_joker(c, wild_rank):
                naturals.append(parse_card(c))

        if not naturals:
            return True

        ranks = {rank for rank, _ in naturals}
        if len(ranks) != 1:
            return False

        suits = [suit for _, suit in naturals]
        if len(set(suits)) != len(suits):
            return False

        return True

    @classmethod
    def classify_group(cls, group: List[str], wild_rank: Optional[str]) -> str:
        """Return 'PURE_SEQUENCE', 'IMPURE_SEQUENCE', 'SET', or 'INVALID'."""
        if cls.is_pure_sequence(group):
            return 'PURE_SEQUENCE'
        if cls.is_impure_sequence(group, wild_rank):
            return 'IMPURE_SEQUENCE'
        if cls.is_set(group, wild_rank):
            return 'SET'
        return 'INVALID'

    @classmethod
    def validate_declaration(
        cls,
        hand: List[str],
        wild_joker_card: str,
        groups: Optional[List[List[str]]] = None,
    ) -> Dict:
        """
        Validate a 13-card Rummy declaration.
        If `groups` is provided, verifies exact multiset match against `hand` and validates each group.
        If `groups` is omitted, searches for a valid meld partition automatically.
        """
        if len(hand) != HAND_SIZE:
            return {
                'valid': False,
                'reason': f'Declaration requires exactly {HAND_SIZE} cards (found {len(hand)}).',
                'score': cls.calculate_hand_points(hand, wild_joker_card),
                'groups': [],
            }

        wild_rank = get_wild_rank(wild_joker_card)

        if groups is not None:
            flat = [c.strip().upper() for grp in groups for c in grp]
            hand_norm = [c.strip().upper() for c in hand]
            if Counter(flat) != Counter(hand_norm):
                return {
                    'valid': False,
                    'reason': 'Submitted groups do not match the cards in your hand.',
                    'score': cls.calculate_hand_points(hand, wild_joker_card),
                    'groups': [],
                }

            classified = []
            pure_count = 0
            seq_count = 0
            invalid_cards: List[str] = []

            for grp in groups:
                grp_norm = [c.strip().upper() for c in grp]
                kind = cls.classify_group(grp_norm, wild_rank)
                classified.append({'type': kind, 'cards': grp_norm})
                if kind == 'PURE_SEQUENCE':
                    pure_count += 1
                    seq_count += 1
                elif kind == 'IMPURE_SEQUENCE':
                    seq_count += 1
                elif kind == 'INVALID':
                    invalid_cards.extend(grp_norm)

            if invalid_cards:
                return {
                    'valid': False,
                    'reason': 'One or more card groups are invalid.',
                    'score': cls.calculate_hand_points(hand, wild_joker_card, groups),
                    'groups': classified,
                }
            if pure_count < 1:
                return {
                    'valid': False,
                    'reason': 'At least 1 Pure Sequence is required for a valid declaration.',
                    'score': cls.calculate_hand_points(hand, wild_joker_card),
                    'groups': classified,
                }
            if seq_count < 2:
                return {
                    'valid': False,
                    'reason': 'At least 2 Sequences (including 1 Pure Sequence) are required.',
                    'score': cls.calculate_hand_points(hand, wild_joker_card, groups),
                    'groups': classified,
                }

            return {
                'valid': True,
                'reason': 'Valid Rummy declaration.',
                'score': 0,
                'groups': classified,
            }

        # Auto-partition fallback when client does not send explicit groups
        partition = cls._find_valid_partition([c.strip().upper() for c in hand], wild_rank)
        if partition is not None:
            return {
                'valid': True,
                'reason': 'Valid Rummy declaration.',
                'score': 0,
                'groups': partition,
            }

        return {
            'valid': False,
            'reason': 'Hand does not form a valid Rummy declaration (need >= 2 sequences with >= 1 pure sequence and valid sets).',
            'score': cls.calculate_hand_points(hand, wild_joker_card),
            'groups': [],
        }

    @classmethod
    def calculate_hand_points(
        cls,
        hand: List[str],
        wild_joker_card: str,
        groups: Optional[List[List[str]]] = None,
    ) -> int:
        """
        Calculate deadwood penalty points (0..80).
        If groups are provided and contain >= 1 pure sequence, only invalid groups count;
        otherwise all non-joker cards count, capped at 80.
        """
        wild_rank = get_wild_rank(wild_joker_card)
        if groups:
            flat = [c.strip().upper() for grp in groups for c in grp]
            hand_norm = [c.strip().upper() for c in hand]
            if Counter(flat) == Counter(hand_norm):
                has_pure = any(cls.is_pure_sequence([c.strip().upper() for c in g]) for g in groups)
                if has_pure:
                    total = 0
                    for g in groups:
                        g_norm = [c.strip().upper() for c in g]
                        if cls.classify_group(g_norm, wild_rank) == 'INVALID':
                            total += sum(card_points(c, wild_rank) for c in g_norm)
                    return min(total, MAX_PENALTY_POINTS)

        total = sum(card_points(c, wild_rank) for c in hand)
        return min(total, MAX_PENALTY_POINTS)

    @classmethod
    def _find_valid_partition(cls, cards: List[str], wild_rank: Optional[str]) -> Optional[List[Dict]]:
        """
        Backtracking solver for 13-card Rummy meld partition.
        Explores partitions of size 3..5 per meld, checking pure sequence + >=2 sequences.
        """
        from itertools import combinations

        n = len(cards)
        indexed = list(enumerate(cards))

        def backtrack(remaining_indices: Tuple[int, ...], pure_cnt: int, seq_cnt: int, acc: List[Dict]):
            if not remaining_indices:
                if pure_cnt >= 1 and seq_cnt >= 2:
                    return acc
                return None

            if len(remaining_indices) < 3:
                return None

            first = remaining_indices[0]
            rest = remaining_indices[1:]

            for size in (3, 4, 5):
                if size - 1 > len(rest):
                    continue
                for combo in combinations(rest, size - 1):
                    group_idx = (first,) + combo
                    group_cards = [cards[i] for i in group_idx]
                    kind = cls.classify_group(group_cards, wild_rank)
                    if kind == 'INVALID':
                        continue
                    new_rem = tuple(i for i in remaining_indices if i not in group_idx)
                    res = backtrack(
                        new_rem,
                        pure_cnt + (1 if kind == 'PURE_SEQUENCE' else 0),
                        seq_cnt + (1 if kind in ('PURE_SEQUENCE', 'IMPURE_SEQUENCE') else 0),
                        acc + [{'type': kind, 'cards': group_cards}],
                    )
                    if res is not None:
                        return res
            return None

        return backtrack(tuple(range(n)), 0, 0, [])

