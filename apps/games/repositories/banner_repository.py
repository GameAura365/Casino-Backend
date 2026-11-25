"""
Banner Repository.
Encapsulates database queries for CMS Banners.
"""
from apps.games.models import PlatformBanner
from core.exceptions import EntityNotFoundException


class BannerRepository:
    """Repository handling PlatformBanner queries."""

    @classmethod
    def get_active_slider_banners(cls):
        return PlatformBanner.objects.filter(is_active=True).order_by('slot_number')

    @classmethod
    def get_all(cls):
        return PlatformBanner.objects.all().order_by('slot_number')

    @classmethod
    def get_by_id_or_slot(cls, identifier):
        if str(identifier).isdigit():
            b = PlatformBanner.objects.filter(id=int(identifier)).first()
            if not b:
                b = PlatformBanner.objects.filter(slot_number=int(identifier)).first()
        else:
            b = PlatformBanner.objects.filter(slot_title__iexact=str(identifier)).first()

        if not b:
            raise EntityNotFoundException(message=f"Banner '{identifier}' not found.")
        return b

