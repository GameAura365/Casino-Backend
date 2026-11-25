"""
Dragon Tiger App Configuration.
"""
from django.apps import AppConfig


class DragonTigerConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.games.dragon_tiger'
    label = 'dragon_tiger'
    verbose_name = 'Dragon Tiger Casino Game'

