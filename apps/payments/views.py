from rest_framework import generics, permissions
from .models import TopUpOrder, WithdrawalRequest
from .serializers import TopUpOrderSerializer, WithdrawalRequestSerializer


class TopUpCreateView(generics.CreateAPIView):
    """
    Initiate a coin top-up purchase request.
    """
    serializer_class = TopUpOrderSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class WithdrawalCreateView(generics.CreateAPIView):
    """
    Submit a withdrawal request for winning coins.
    """
    serializer_class = WithdrawalRequestSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)
