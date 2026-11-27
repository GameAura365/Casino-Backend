"""
Server-Side Cryptographic Deck & Card Distribution Service.
Uses Python's `secrets` module (CSPRNG) so card order cannot be predicted or manipulated.
"""
import secrets
from typing import List, Tuple
from apps.games.rummy.constants import SUITS, RANKS, HAND_SIZE, PRINTED_JOKER_CODE


class RummyDeckService:
    """Generates, shuffles, and deals 13-card Rummy decks securely on the server."""

    @staticmethod
    def build_deck(num_players: int) -> List[str]:
        """
        Build 1 deck (53 cards) for 2 players, or 2 decks (106 cards) for 3-6 players.
        """
        num_decks = 1 if num_players <= 2 else 2
        deck: List[str] = []
        for _ in range(num_decks):
            for suit in SUITS:
                for rank in RANKS:
                    deck.append(f"{rank}_{suit}")
            deck.append(PRINTED_JOKER_CODE)
        return deck

    @staticmethod
    def shuffle_deck(deck: List[str]) -> List[str]:
        """Cryptographic Fisher-Yates shuffle using secrets.randbelow."""
        shuffled = list(deck)
        for i in range(len(shuffled) - 1, 0, -1):
            j = secrets.randbelow(i + 1)
            shuffled[i], shuffled[j] = shuffled[j], shuffled[i]
        return shuffled

    @classmethod
    def deal_game(cls, num_players: int) -> Tuple[List[List[str]], List[str], List[str], str]:
        """
        Deals 13 cards to each player, picks 1 wild joker card, and places 1 card in open pile.
        Returns: (hands, remaining_closed_deck, open_pile, wild_joker_card)
        """
        deck = cls.shuffle_deck(cls.build_deck(num_players))
        hands: List[List[str]] = [[] for _ in range(num_players)]

        # Deal round-robin 13 cards per player
        for _ in range(HAND_SIZE):
            for p_idx in range(num_players):
                hands[p_idx].append(deck.pop())

        # Select wild joker indicator (if printed joker drawn, fallback to A_SPADES as indicator)
        wild_joker = deck.pop()
        if wild_joker == PRINTED_JOKER_CODE:
            wild_joker = 'A_SPADES'

        # First card on open discard pile
        first_open = deck.pop()
        open_pile = [first_open]

        return hands, deck, open_pile, wild_joker

