from django.contrib import admin
from .models import Wallet, WalletTransaction, CoinPurchaseRequest, CoinSellingRequest


class WalletTransactionInline(admin.TabularInline):
    model = WalletTransaction
    extra = 0
    can_delete = False
    readonly_fields = (
        'tx_id',
        'transaction_type',
        'category',
        'amount',
        'available_balance_before',
        'available_balance_after',
        'locked_balance_before',
        'locked_balance_after',
        'performed_by',
        'created_at',
    )


@admin.register(Wallet)
class WalletAdmin(admin.ModelAdmin):
    list_display = (
        'user',
        'available_coins',
        'locked_coins',
        'total_balance_display',
        'is_locked',
        'updated_at',
    )
    list_filter = ('is_locked',)
    search_fields = ('user__username', 'user__email', 'user__phone')
    readonly_fields = ('created_at', 'updated_at')
    inlines = [WalletTransactionInline]

    def total_balance_display(self, obj):
        return f"{obj.total_balance} Coins"
    total_balance_display.short_description = "Total Balance"


@admin.register(WalletTransaction)
class WalletTransactionAdmin(admin.ModelAdmin):
    list_display = (
        'tx_id',
        'user',
        'transaction_type',
        'category',
        'amount',
        'available_balance_after',
        'locked_balance_after',
        'performed_by',
        'created_at',
    )
    list_filter = ('transaction_type', 'category', 'created_at')
    search_fields = ('tx_id', 'user__username', 'reference_id', 'description')
    readonly_fields = [f.name for f in WalletTransaction._meta.fields]

    def has_add_permission(self, request):
        return False  # Ledger entries must only be produced via WalletService

    def has_delete_permission(self, request, obj=None):
        return False  # Ledger entries are immutable!


@admin.register(CoinPurchaseRequest)
class CoinPurchaseRequestAdmin(admin.ModelAdmin):
    list_display = (
        'request_id',
        'user',
        'agent',
        'amount',
        'status',
        'payment_mode',
        'payment_reference',
        'verified_at',
        'created_at',
    )
    list_filter = ('status', 'payment_mode', 'created_at')
    search_fields = (
        'request_id',
        'user__username',
        'user__email',
        'agent__username',
        'payment_reference',
    )
    readonly_fields = ('request_id', 'created_at', 'updated_at')


@admin.register(CoinSellingRequest)
class CoinSellingRequestAdmin(admin.ModelAdmin):
    list_display = (
        'request_id',
        'user',
        'agent',
        'amount',
        'status',
        'payout_mode',
        'payment_reference',
        'approved_at',
        'payment_confirmed_at',
        'created_at',
    )
    list_filter = ('status', 'payout_mode', 'created_at')
    search_fields = (
        'request_id',
        'user__username',
        'user__email',
        'agent__username',
        'payment_reference',
        'upi_id',
        'account_number',
    )
    readonly_fields = ('request_id', 'created_at', 'updated_at')

