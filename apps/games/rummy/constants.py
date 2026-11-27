"""
Constants, Card Definitions, Scoring Rules, and Event Names for Real Money Rummy.
"""
from decimal import Decimal

SUITS = ('SPADES', 'HEARTS', 'DIAMONDS', 'CLUBS')
RANKS = ('A', '2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K')
RANK_ORDER = {rank: idx + 1 for idx, rank in enumerate(RANKS)}  # A=1 .. K=13
PRINTED_JOKER_CODE = 'JOKER'

HAND_SIZE = 13
DEFAULT_TURN_SECONDS = 30
DEFAULT_COMMISSION_RATE = Decimal('0.10')  # 10% platform commission
MAX_PENALTY_POINTS = 80
FIRST_DROP_POINTS = 20
MIDDLE_DROP_POINTS = 40
FULL_COUNT_POINTS = 80

# Card point values for deadwood calculation (A, J, Q, K = 10; 2-10 = face value; Joker = 0)
CARD_POINTS = {
    'A': 10,
    '2': 2,
    '3': 3,
    '4': 4,
    '5': 5,
    '6': 6,
    '7': 7,
    '8': 8,
    '9': 9,
    '10': 10,
    'J': 10,
    'Q': 10,
    'K': 10,
}

# WebSocket Event Types
WS_EVENT_ROOM_JOINED = 'room_joined'
WS_EVENT_GAME_STARTED = 'game_started'
WS_EVENT_CARD_DISTRIBUTED = 'card_distributed'
WS_EVENT_TURN_CHANGED = 'turn_changed'
WS_EVENT_TIMER_UPDATED = 'timer_updated'
WS_EVENT_CARD_DRAWN = 'card_drawn'
WS_EVENT_CARD_DISCARDED = 'card_discarded'
WS_EVENT_PLAYER_DECLARED = 'player_declared'
WS_EVENT_GAME_COMPLETED = 'game_completed'
WS_EVENT_WALLET_UPDATED = 'wallet_updated'

