"""
Database models for Multiplayer Games and Platform Game Configurations.
"""
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.text import slugify


class Game(models.Model):
    """
    Core Game configuration model.
    Configured and managed by administrators to define entry coin limits,
    rake/platform fees, supported player counts, and gameplay rules.
    """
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

    class Status(models.TextChoices):
        ACTIVE = 'ACTIVE', 'Active & Playable'
        MAINTENANCE = 'MAINTENANCE', 'Under Maintenance'
        INACTIVE = 'INACTIVE', 'Inactive / Disabled'

    # Identification & Presentation
    title = models.CharField(
        max_length=100,
        unique=True,
        verbose_name="Game Title",
        help_text="Display title of the game (e.g. Ludo Supreme, Classic Rummy)"
    )
    slug = models.SlugField(
        max_length=120,
        unique=True,
        blank=True,
        db_index=True,
        verbose_name="Game Slug",
        help_text="URL-safe unique identifier"
    )
    game_type = models.CharField(
        max_length=30,
        choices=GameType.choices,
        default=GameType.CUSTOM,
        db_index=True,
        verbose_name="Game Category / Engine Type"
    )
    description = models.TextField(
        blank=True,
        verbose_name="Description",
        help_text="Overview of the game, features, and user guide"
    )
    icon = models.ImageField(
        upload_to='games/icons/',
        null=True,
        blank=True,
        verbose_name="Game Icon / Thumbnail"
    )
    banner = models.ImageField(
        upload_to='games/banners/',
        null=True,
        blank=True,
        verbose_name="Lobby Banner Image"
    )

    # Operational Status
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
        verbose_name="Game Status"
    )
    is_active = models.BooleanField(
        default=True,
        db_index=True,
        verbose_name="Is Active",
        help_text="Master toggle. If False, rooms cannot be created or played."
    )

    # 6. Configure Game Entry Coin Limits
    min_entry_coins = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('10.00'),
        verbose_name="Minimum Entry Coins",
        help_text="Minimum coin entry stake required to create or join a room"
    )
    max_entry_coins = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('5000.00'),
        verbose_name="Maximum Entry Coins",
        help_text="Maximum allowed entry coin stake for this game"
    )
    platform_fee_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('5.00'),
        verbose_name="Platform Fee (%)",
        help_text="Platform commission (rake) percentage deducted from winning pot (e.g. 5.00 for 5%)"
    )
    preset_entry_stakes = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Preset Entry Stakes",
        help_text="List of quick-select entry coin values e.g. [10, 25, 50, 100, 250, 500, 1000]"
    )

    # 7. Configure Game Rules and Supported Player Counts
    min_players = models.PositiveIntegerField(
        default=2,
        verbose_name="Minimum Players",
        help_text="Minimum players needed to start a match (must be >= 2)"
    )
    max_players = models.PositiveIntegerField(
        default=4,
        verbose_name="Maximum Players",
        help_text="Maximum capacity of a room for this game"
    )
    supported_player_counts = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Supported Player Counts",
        help_text="Discrete allowed player configurations e.g. [2, 4]"
    )
    rules_text = models.TextField(
        blank=True,
        verbose_name="Game Rules & Guide",
        help_text="Detailed rules, match structure, scoring, and win conditions"
    )
    rules_config = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="Rules Configuration",
        help_text="Structured game engine parameters e.g. turn_timeout_seconds, max_rounds, dice_count"
    )

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'games'
        verbose_name = 'Game'
        verbose_name_plural = 'Games'
        ordering = ['title']
        constraints = [
            models.CheckConstraint(
                check=models.Q(min_entry_coins__gt=0),
                name='check_game_positive_min_entry'
            ),
            models.CheckConstraint(
                check=models.Q(max_entry_coins__gte=models.F('min_entry_coins')),
                name='check_game_max_entry_gte_min'
            ),
            models.CheckConstraint(
                check=models.Q(platform_fee_percent__gte=0) & models.Q(platform_fee_percent__lte=100),
                name='check_game_fee_percentage_valid'
            ),
            models.CheckConstraint(
                check=models.Q(min_players__gte=2),
                name='check_game_min_players_valid'
            ),
            models.CheckConstraint(
                check=models.Q(max_players__gte=models.F('min_players')),
                name='check_game_max_players_gte_min'
            ),
        ]

    @property
    def is_playable(self) -> bool:
        """Determines if the game is currently available for room creation and gameplay."""
        return self.is_active and self.status == self.Status.ACTIVE

    def clean(self):
        """Domain validations for game limits and player configurations."""
        base_slug = slugify(self.slug or self.title) or "game"
        slug = base_slug
        counter = 1
        while Game.objects.filter(slug=slug).exclude(pk=self.pk).exists():
            slug = f"{base_slug}-{counter}"
            counter += 1
        self.slug = slug

        if self.min_entry_coins <= Decimal('0.00'):
            raise ValidationError({'min_entry_coins': 'Minimum entry coins must be greater than zero.'})

        if self.max_entry_coins < self.min_entry_coins:
            raise ValidationError({
                'max_entry_coins': f'Maximum entry coins ({self.max_entry_coins}) cannot be less than minimum entry coins ({self.min_entry_coins}).'
            })

        if not (Decimal('0.00') <= self.platform_fee_percent <= Decimal('100.00')):
            raise ValidationError({'platform_fee_percent': 'Platform fee percentage must be between 0.00% and 100.00%.'})

        if self.min_players < 2:
            raise ValidationError({'min_players': 'Minimum players must be at least 2.'})

        if self.max_players < self.min_players:
            raise ValidationError({
                'max_players': f'Maximum players ({self.max_players}) cannot be less than minimum players ({self.min_players}).'
            })

        if self.supported_player_counts:
            if not isinstance(self.supported_player_counts, list):
                raise ValidationError({'supported_player_counts': 'Supported player counts must be a list of integers.'})
            for count in self.supported_player_counts:
                if not isinstance(count, int) or count < self.min_players or count > self.max_players:
                    raise ValidationError({
                        'supported_player_counts': f'Each supported player count ({count}) must be an integer between {self.min_players} and {self.max_players}.'
                    })

    def save(self, *args, **kwargs):
        self.clean()
        # Ensure supported_player_counts default if empty
        if not self.supported_player_counts and self.min_players and self.max_players:
            if self.min_players == self.max_players:
                self.supported_player_counts = [self.min_players]
            else:
                self.supported_player_counts = [self.min_players, self.max_players]

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.title} ({self.game_type}) [{self.status}]"


class PlatformBanner(models.Model):
    """
    CMS Banner model for hero sliders and promotional campaigns.
    Managed by administrators via CMS Banners in Admin Panel.
    """
    SECTION_CHOICES = (
        ('main_slider', 'Main Hero Slider'),
        ('promo', 'Promotional Banner'),
    )

    slot_number = models.PositiveIntegerField(default=1, verbose_name="Slot Order")
    slot_title = models.CharField(max_length=120, blank=True, default="", verbose_name="Slot Title")
    section = models.CharField(max_length=40, choices=SECTION_CHOICES, default='main_slider', db_index=True)
    title = models.CharField(max_length=150, blank=True, default="", verbose_name="Banner Title")
    subtitle = models.CharField(max_length=255, blank=True, default="", verbose_name="Banner Subtitle")
    tag = models.CharField(max_length=50, blank=True, default="POPULAR", verbose_name="Tag Badge")
    image_url = models.TextField(verbose_name="Image URL / Base64")
    link_url = models.CharField(max_length=255, blank=True, default="/casino", verbose_name="Destination Link")
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'platform_banners'
        ordering = ['slot_number', '-created_at']
        verbose_name = 'Platform Banner'
        verbose_name_plural = 'Platform Banners'

    def __str__(self):
        return f"Banner #{self.slot_number}: {self.title or self.slot_title}"

