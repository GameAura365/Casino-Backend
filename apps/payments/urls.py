from django.urls import path
from .views import TopUpCreateView, WithdrawalCreateView

app_name = 'payments'

urlpatterns = [
    path('topup/', TopUpCreateView.as_view(), name='topup-create'),
    path('withdraw/', WithdrawalCreateView.as_view(), name='withdraw-create'),
]
