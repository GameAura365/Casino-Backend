"""
Banner Domain Business Logic Service.
"""
from apps.games.models import PlatformBanner
from apps.games.repositories import BannerRepository


class BannerService:
    """Service handling CMS promotional and hero banners."""

    @classmethod
    def get_hero_banners(cls):
        return BannerRepository.get_active_slider_banners()

    @classmethod
    def get_all_banners(cls):
        return BannerRepository.get_all()

    @classmethod
    def get_banner(cls, slot_id):
        return BannerRepository.get_by_id_or_slot(slot_id)

