from django.contrib import admin
from .models import TopUpOrder, WithdrawalRequest


@admin.register(TopUpOrder)
class TopUpOrderAdmin(admin.ModelAdmin):
    list_display = ('order_id', 'user', 'fiat_amount', 'coins_awarded', 'payment_gateway', 'status', 'created_at')
    list_filter = ('status', 'payment_gateway')
    search_fields = ('order_id', 'user__username', 'gateway_reference')


@admin.register(WithdrawalRequest)
class WithdrawalRequestAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'coins_amount', 'fiat_amount', 'status', 'created_at')
    list_filter = ('status',)
    search_fields = ('user__username',)
