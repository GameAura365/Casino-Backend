"""
Coin Request Repository.
Handles queries for CoinPurchaseRequest and CoinSellingRequest.
"""
from django.db.models import Q
from apps.wallet.models import CoinPurchaseRequest, CoinSellingRequest
from core.exceptions import EntityNotFoundException


class RequestRepository:
    """Repository handling user purchase and selling requests."""

    @classmethod
    def get_purchase_request(cls, request_id: str, lock: bool = False) -> CoinPurchaseRequest:
        req_str = str(request_id).strip()
        qs = CoinPurchaseRequest.objects.select_related('user', 'agent', 'user__user_profile')
        if lock:
            qs = qs.select_for_update()

        if req_str.isdigit():
            req = qs.filter(id=int(req_str)).first()
        else:
            req = qs.filter(request_id__iexact=req_str).first()

        if not req:
            raise EntityNotFoundException(message=f"Coin purchase request '{request_id}' not found.")
        return req

    @classmethod
    def get_selling_request(cls, request_id: str, lock: bool = False) -> CoinSellingRequest:
        req_str = str(request_id).strip()
        qs = CoinSellingRequest.objects.select_related('user', 'agent', 'user__user_profile')
        if lock:
            qs = qs.select_for_update()

        if req_str.isdigit():
            req = qs.filter(id=int(req_str)).first()
        else:
            req = qs.filter(request_id__iexact=req_str).first()

        if not req:
            raise EntityNotFoundException(message=f"Coin selling request '{request_id}' not found.")
        return req

    @classmethod
    def get_agent_user_requests(cls, agent_user, request_type: str = "ALL"):
        """Returns requests assigned to the agent."""
        purchases = CoinPurchaseRequest.objects.filter(
            Q(agent=agent_user) | Q(user__user_profile__agent=agent_user)
        ).select_related('user', 'user__user_profile').order_by('-created_at')

        sellings = CoinSellingRequest.objects.filter(
            Q(agent=agent_user) | Q(user__user_profile__agent=agent_user)
        ).select_related('user', 'user__user_profile').order_by('-created_at')

        return purchases, sellings

