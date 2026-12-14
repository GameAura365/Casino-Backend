"""Django Admin registration for CricketBet."""
from django.contrib import admin

from .models import CricketBet


@admin.register(CricketBet)
class CricketBetAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'bet_category', 'selection', 'side', 'odds', 'stake', 'status', 'created_at')
    list_filter = ('bet_category', 'side', 'status')
    search_fields = ('match_id', 'match_name', 'selection', 'reference_id', 'user__username')

