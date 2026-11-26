from django.apps import AppConfig


class Lucky7Config(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.games.lucky_7'
    label = 'lucky_7'
    verbose_name = 'Lucky 7 Dice Game'

