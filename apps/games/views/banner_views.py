"""
Banner Views.
Thin controller for CMS hero promotional banners.
"""
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny
from core.permissions import IsAdminRole
from core.utils import standard_response
from apps.games.serializers import PlatformBannerSerializer
from apps.games.services import BannerService


class PublicHeroBannersView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        banners = BannerService.get_hero_banners()
        serializer = PlatformBannerSerializer(banners, many=True)
        return standard_response(data=serializer.data, message="Hero banners retrieved successfully")


class AdminBannerListCreateView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        banners = BannerService.get_all_banners()
        serializer = PlatformBannerSerializer(banners, many=True)
        return standard_response(data=serializer.data, message="All banners retrieved successfully")


class AdminBannerDetailView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, slot_id):
        banner = BannerService.get_banner(slot_id)
        serializer = PlatformBannerSerializer(banner)
        return standard_response(data=serializer.data, message="Banner details retrieved")

