"""
Django Admin registration for Users domain.
"""
from django.contrib import admin
from .models import User, UserProfile, AgentProfile

try:
    if not admin.site.is_registered(User):
        admin.site.register(User)
except Exception:
    pass

try:
    if not admin.site.is_registered(UserProfile):
        admin.site.register(UserProfile)
except Exception:
    pass

try:
    if not admin.site.is_registered(AgentProfile):
        admin.site.register(AgentProfile)
except Exception:
    pass

