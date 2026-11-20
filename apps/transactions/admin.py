from django.contrib import admin
from .models import Transaction


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ('tx_id', 'user', 'tx_type', 'amount', 'status', 'created_at')
    list_filter = ('tx_type', 'status', 'created_at')
    search_fields = ('tx_id', 'user__username', 'description')
