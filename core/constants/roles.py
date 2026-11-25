"""
User and Agent Role Constants.
"""
from django.db import models


class UserRole(models.TextChoices):
    ADMIN = 'ADMIN', 'Admin'
    AGENT = 'AGENT', 'Agent'
    USER = 'USER', 'Player / User'


# Alias for backward-compatibility
Role = UserRole


class AgentStatus(models.TextChoices):
    ACTIVE = 'ACTIVE', 'Active'
    SUSPENDED = 'SUSPENDED', 'Suspended'
    INACTIVE = 'INACTIVE', 'Inactive'
