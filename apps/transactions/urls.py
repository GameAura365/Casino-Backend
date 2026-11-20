from django.urls import path
from .views import UserTransactionListView

app_name = 'transactions'

urlpatterns = [
    path('history/', UserTransactionListView.as_view(), name='transaction-history'),
]
