"""
Banner Serializers.
"""
from rest_framework import serializers
from apps.games.models import PlatformBanner


class PlatformBannerSerializer(serializers.ModelSerializer):
    class Meta:
        model = PlatformBanner
        fields = (
            'id',
            'slot_number',
            'slot_title',
            'section',
            'title',
            'subtitle',
            'tag',
            'image_url',
            'link_url',
            'is_active',
            'created_at',
        )

