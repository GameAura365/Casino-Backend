"""
Dragon Tiger Card Engine.
Generates authentic card decks, realistic dealt cards, and outcome evaluations.
"""
import random
from typing import Tuple, Dict, Any
from apps.games.dragon_tiger.constants import DragonTigerSelection

SUITS = [
    {"name": "hearts", "symbol": "♥"},
    {"name": "diamonds", "symbol": "♦"},
    {"name": "clubs", "symbol": "♣"},
    {"name": "spades", "symbol": "♠"},
]

RANKS = [
    {"rank": "A", "value": 1},
    {"rank": "2", "value": 2},
    {"rank": "3", "value": 3},
    {"rank": "4", "value": 4},
    {"rank": "5", "value": 5},
    {"rank": "6", "value": 6},
    {"rank": "7", "value": 7},
    {"rank": "8", "value": 8},
    {"rank": "9", "value": 9},
    {"rank": "10", "value": 10},
    {"rank": "J", "value": 11},
    {"rank": "Q", "value": 12},
    {"rank": "K", "value": 13},
]


class CardEngine:
    """Card generation and hand resolution engine."""

    @classmethod
    def _create_card(cls, rank_info: dict, suit_info: dict) -> Dict[str, Any]:
        return {
            "rank": rank_info["rank"],
            "value": rank_info["value"],
            "suit": suit_info["name"],
            "symbol": suit_info["symbol"],
            "display": f"{rank_info['rank']}{suit_info['symbol']}"
        }

    @classmethod
    def deal_cards_for_result(cls, target_result: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Generates realistic Dragon and Tiger cards matching the target result.
        - DRAGON: Dragon card value > Tiger card value
        - TIGER: Tiger card value > Dragon card value
        - TIE: Dragon card value == Tiger card value
        """
        suits_sample = random.sample(SUITS, 2)
        suit_dragon, suit_tiger = suits_sample[0], suits_sample[1]

        if target_result == DragonTigerSelection.TIE:
            # Same rank, different suits
            rank = random.choice(RANKS)
            card_dragon = cls._create_card(rank, suit_dragon)
            card_tiger = cls._create_card(rank, suit_tiger)
            return card_dragon, card_tiger

        if target_result == DragonTigerSelection.DRAGON:
            # Dragon higher than Tiger
            # Pick tiger value from 1 to 12, dragon value from (tiger_val + 1) to 13
            tiger_val = random.randint(1, 12)
            dragon_val = random.randint(tiger_val + 1, 13)
            rank_tiger = next(r for r in RANKS if r["value"] == tiger_val)
            rank_dragon = next(r for r in RANKS if r["value"] == dragon_val)
            return cls._create_card(rank_dragon, suit_dragon), cls._create_card(rank_tiger, suit_tiger)

        # Default to TIGER: Tiger higher than Dragon
        dragon_val = random.randint(1, 12)
        tiger_val = random.randint(dragon_val + 1, 13)
        rank_dragon = next(r for r in RANKS if r["value"] == dragon_val)
        rank_tiger = next(r for r in RANKS if r["value"] == tiger_val)
        return cls._create_card(rank_dragon, suit_dragon), cls._create_card(rank_tiger, suit_tiger)

    @classmethod
    def evaluate_cards(cls, dragon_card: dict, tiger_card: dict) -> str:
        """Determines natural winner from card values."""
        d_val = dragon_card.get("value", 0)
        t_val = tiger_card.get("value", 0)
        if d_val > t_val:
            return DragonTigerSelection.DRAGON
        elif t_val > d_val:
            return DragonTigerSelection.TIGER
        else:
            return DragonTigerSelection.TIE

