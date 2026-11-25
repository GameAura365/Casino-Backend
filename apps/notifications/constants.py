"""
Notification Domain Constants.
"""
from django.db import models


class NotificationType(models.TextChoices):
    SYSTEM = 'SYSTEM', 'System Alert'
    TRANSACTION = 'TRANSACTION', 'Coin Transaction'
    GAME = 'GAME', 'Game Event'
    PROMOTION = 'PROMOTION', 'Promotion'


class EventType(models.TextChoices):
    REGISTRATION_SUCCESS = 'REGISTRATION_SUCCESS', 'Registration Success'
    USER_COIN_PURCHASE_REQUEST = 'USER_COIN_PURCHASE_REQUEST', 'User Coin Purchase Request'
    AGENT_PURCHASE_APPROVED = 'AGENT_PURCHASE_APPROVED', 'Agent Purchase Approved'
    AGENT_PURCHASE_REJECTED = 'AGENT_PURCHASE_REJECTED', 'Agent Purchase Rejected'
    USER_COIN_SELLING_REQUEST = 'USER_COIN_SELLING_REQUEST', 'User Coin Selling Request'
    AGENT_SELLING_APPROVED = 'AGENT_SELLING_APPROVED', 'Agent Selling Approved'
    AGENT_SELLING_REJECTED = 'AGENT_SELLING_REJECTED', 'Agent Selling Rejected'
    AGENT_COIN_PURCHASE_REQUEST = 'AGENT_COIN_PURCHASE_REQUEST', 'Agent Coin Purchase Request'
    ADMIN_COIN_ALLOCATION = 'ADMIN_COIN_ALLOCATION', 'Admin Coin Allocation'
    GAME_START = 'GAME_START', 'Game Start'
    GAME_WIN = 'GAME_WIN', 'Game Win'
    GAME_LOSS = 'GAME_LOSS', 'Game Loss'
    GAME_CANCEL = 'GAME_CANCEL', 'Game Cancellation'
    PASSWORD_RESET_REQUEST = 'PASSWORD_RESET_REQUEST', 'Password Reset Request'
    SYSTEM = 'SYSTEM', 'System Alert'


class Category(models.TextChoices):
    ACCOUNT = 'ACCOUNT', 'Account & Identity'
    WALLET = 'WALLET', 'Wallet & Coins'
    GAME = 'GAME', 'Game & Matchmaking'
    SYSTEM = 'SYSTEM', 'System & Platform'

