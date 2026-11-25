"""
Platform CMS Banner Model.
Database schema mapped to 'platform_banners' table.
"""
from django.db import models


class PlatformBanner(models.Model):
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
        app_label = 'games'
        ordering = ['slot_number', '-created_at']
        verbose_name = 'Platform Banner'
        verbose_name_plural = 'Platform Banners'

    def __str__(self):
        return f"Banner #{self.slot_number}: {self.title or self.slot_title}"

