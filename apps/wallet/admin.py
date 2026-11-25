"""
Wallet Django Admin registration.
"""
from django.contrib import admin
from apps.wallet.models import Wallet, WalletTransaction, CoinPurchaseRequest, CoinSellingRequest

try:
    if not admin.site.is_registered(Wallet):
        admin.site.register(Wallet)
except Exception:
    pass

try:
    if not admin.site.is_registered(WalletTransaction):
        admin.site.register(WalletTransaction)
except Exception:
    pass

try:
    if not admin.site.is_registered(CoinPurchaseRequest):
        admin.site.register(CoinPurchaseRequest)
except Exception:
    pass

try:
    if not admin.site.is_registered(CoinSellingRequest):
        admin.site.register(CoinSellingRequest)
except Exception:
    pass

