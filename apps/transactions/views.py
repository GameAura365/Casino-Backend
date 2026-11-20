from rest_framework import generics, permissions
from .models import Transaction
from .serializers import TransactionSerializer


class UserTransactionListView(generics.ListAPIView):
    """
    List transactions for the authenticated user.
    """
    serializer_class = TransactionSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Transaction.objects.filter(user=self.request.user)
