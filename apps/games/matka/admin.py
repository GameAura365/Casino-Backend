from django.contrib import admin
from .models import MatkaMarket, MatkaRate, MatkaResult, MatkaBet, MatkaSettlement, MatkaHoliday


@admin.register(MatkaMarket)
class MatkaMarketAdmin(admin.ModelAdmin):
    list_display = ('market_id', 'name', 'open_time', 'close_time', 'live_status', 'current_result')
    list_filter = ('live_status', 'status')
    search_fields = ('market_id', 'name')


@admin.register(MatkaRate)
class MatkaRateAdmin(admin.ModelAdmin):
    list_display = ('game_type_id', 'game_type_name', 'payout_ratio', 'payout_multiplier', 'min_bet', 'max_bet', 'enabled')


@admin.register(MatkaResult)
class MatkaResultAdmin(admin.ModelAdmin):
    list_display = ('result_id', 'market', 'result_date', 'open_pana', 'jodi', 'close_pana', 'stage', 'declared_at')
    list_filter = ('stage', 'result_date')


@admin.register(MatkaBet)
class MatkaBetAdmin(admin.ModelAdmin):
    list_display = ('bet_id', 'user', 'market', 'game_type', 'session', 'total_amount', 'won_amount', 'status', 'created_at')
    list_filter = ('status', 'game_type', 'session')
    search_fields = ('bet_id', 'user__username', 'market__name')


@admin.register(MatkaSettlement)
class MatkaSettlementAdmin(admin.ModelAdmin):
    list_display = ('settlement_id', 'market', 'declared_result', 'total_bets_evaluated', 'won_bets_count', 'total_credited', 'status')


@admin.register(MatkaHoliday)
class MatkaHolidayAdmin(admin.ModelAdmin):
    list_display = ('holiday_id', 'date', 'market_name', 'reason', 'holiday_type')

