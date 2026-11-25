"""
Matches Domain Constants.
"""
from django.db import models


class RoomStatus(models.TextChoices):
    ACTIVE = 'ACTIVE', 'Active'
    INACTIVE = 'INACTIVE', 'Inactive'
    MAINTENANCE = 'MAINTENANCE', 'Under Maintenance'


class MatchStatus(models.TextChoices):
    WAITING = 'WAITING', 'Waiting for Players'
    PLAYING = 'PLAYING', 'Match in Progress'
    COMPLETED = 'COMPLETED', 'Match Completed'
    CANCELLED = 'CANCELLED', 'Cancelled'


class SessionStatus(models.TextChoices):
    INITIALIZING = 'INITIALIZING', 'Initializing'
    PLAYING = 'PLAYING', 'Playing'
    COMPLETED = 'COMPLETED', 'Completed'
    CANCELLED = 'CANCELLED', 'Cancelled'
    DISRUPTED = 'DISRUPTED', 'Disrupted'

