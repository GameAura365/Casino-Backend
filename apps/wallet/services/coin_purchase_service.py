"""
User Coin Purchase Service.
Orchestrates player-to-agent coin purchase workflow.
"""
from apps.wallets.services import UserCoinPurchaseService as LegacyUserCoinPurchaseService


class CoinPurchaseService:
    """Service handling player coin purchase requests."""

    @classmethod
    def submit_request(cls, user, data: dict):
        return LegacyUserCoinPurchaseService.submit_purchase_request(user=user, data=data)

    @classmethod
    def approve_request(cls, request_id, agent_user, agent_remarks: str = ""):
        return LegacyUserCoinPurchaseService.approve_purchase_request(
            request_id=request_id,
            agent_user=agent_user,
            agent_remarks=agent_remarks,
        )

    @classmethod
    def reject_request(cls, request_id, agent_user, agent_remarks: str = ""):
        return LegacyUserCoinPurchaseService.reject_purchase_request(
            request_id=request_id,
            agent_user=agent_user,
            agent_remarks=agent_remarks,
        )

    @classmethod
    def get_requests(cls, user, status_filter: str = None, search_query: str = None):
        return LegacyUserCoinPurchaseService.get_requests_queryset(
            user=user,
            status_filter=status_filter,
            search_query=search_query,
        )

