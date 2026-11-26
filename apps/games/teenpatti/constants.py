"""
Constants and Enums for Enterprise Teen Patti.
"""
from decimal import Decimal
from django.db import models


class TeenPattiRoomStatus(models.TextChoices):
    OPEN = 'OPEN', 'Open'
    IN_GAME = 'IN_GAME', 'In Game'
    CLOSED = 'CLOSED', 'Closed'


class TeenPattiRoundStatus(models.TextChoices):
    WAITING = 'WAITING', 'Waiting for Deal'
    BETTING = 'BETTING', 'Betting Active'
    COMPLETED = 'COMPLETED', 'Completed'
    CANCELLED = 'CANCELLED', 'Cancelled'


class TeenPattiPlayerStatus(models.TextChoices):
    ACTIVE = 'ACTIVE', 'Active'
    PACKED = 'PACKED', 'Packed / Folded'
    SHOW_LOST = 'SHOW_LOST', 'Lost Show'
    WON = 'WON', 'Winner'


class TeenPattiActionType(models.TextChoices):
    BET = 'BET', 'Initial Bet'
    CALL = 'CALL', 'Call (Chaal)'
    RAISE = 'RAISE', 'Raise'
    SEE_CARDS = 'SEE_CARDS', 'See Cards'
    PACK = 'PACK', 'Pack / Fold'
    SIDESHOW = 'SIDESHOW', 'Side Show'
    SHOW = 'SHOW', 'Show'


class HandRank(models.IntegerChoices):
    HIGH_CARD = 1, 'High Card'
    PAIR = 2, 'Pair'
    COLOR = 3, 'Color (Flush)'
    SEQUENCE = 4, 'Sequence (Straight)'
    PURE_SEQUENCE = 5, 'Pure Sequence (Straight Flush)'
    TRAIL = 6, 'Trail / Trio'


class RequestStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending'
    ACCEPTED = 'ACCEPTED', 'Accepted'
    REJECTED = 'REJECTED', 'Rejected'
    COMPLETED = 'COMPLETED', 'Completed'


DEFAULT_BOOT_AMOUNT = Decimal('10.00')
DEFAULT_MIN_BET = Decimal('10.00')
DEFAULT_MAX_BET = Decimal('50000.00')
MAX_PLAYERS_PER_ROOM = 6

