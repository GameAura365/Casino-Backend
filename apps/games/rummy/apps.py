from django.apps import AppConfig


class RummyConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.games.rummy'
    label = 'rummy'
    verbose_name = 'Real Money Rummy'

