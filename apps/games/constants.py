"""
Game Domain Constants.
"""
from django.db import models


class GameType(models.TextChoices):
    LUDO = 'LUDO', 'Ludo'
    RUMMY = 'RUMMY', 'Rummy'
    POKER = 'POKER', 'Poker'
    TEEN_PATTI = 'TEEN_PATTI', 'Teen Patti'
    COLOR_PREDICTION = 'COLOR_PREDICTION', 'Color Prediction'
    SNAKES_LADDERS = 'SNAKES_LADDERS', 'Snakes & Ladders'
    CARROM = 'CARROM', 'Carrom'
    CHESS = 'CHESS', 'Chess'
    CUSTOM = 'CUSTOM', 'Custom Game'


class GameStatus(models.TextChoices):
    ACTIVE = 'ACTIVE', 'Active & Playable'
    MAINTENANCE = 'MAINTENANCE', 'Under Maintenance'
    INACTIVE = 'INACTIVE', 'Inactive / Disabled'


class BannerSection(models.TextChoices):
    MAIN_SLIDER = 'main_slider', 'Main Hero Slider'
    PROMO = 'promo', 'Promotional Banner'

