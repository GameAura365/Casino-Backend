"""
Core Base Models for Django Gaming Backend.
All domain entities inherit common audit and status timestamps from BaseModel.
"""
from django.db import models


class BaseModel(models.Model):
    """
    Abstract base model providing:
    - created_at: Immutable timestamp of record creation
    - updated_at: Auto-updated timestamp of latest modification
    - is_active: Soft-delete / active status flag
    """
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        abstract = True
        ordering = ['-created_at']

