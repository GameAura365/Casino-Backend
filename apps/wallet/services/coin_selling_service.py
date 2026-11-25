"""
User Coin Selling Service.
Orchestrates player-to-agent coin redemption/cashout workflow.
"""
from apps.wallets.services import UserCoinSellingService as LegacyUserCoinSellingService


class CoinSellingService:
    """Service handling player coin cash-out / selling requests."""

    @classmethod
    def submit_request(cls, user, data: dict):
        return LegacyUserCoinSellingService.submit_selling_request(user=user, data=data)

    @classmethod
    def approve_request(cls, request_id, agent_user, payment_reference: str = "", payment_proof = None, agent_remarks: str = ""):
        return LegacyUserCoinSellingService.approve_selling_request(
            request_id=request_id,
            agent_user=agent_user,
            payment_reference=payment_reference,
            payment_proof=payment_proof,
            agent_remarks=agent_remarks,
        )

    @classmethod
    def reject_request(cls, request_id, agent_user, agent_remarks: str = ""):
        return LegacyUserCoinSellingService.reject_selling_request(
            request_id=request_id,
            agent_user=agent_user,
            agent_remarks=agent_remarks,
        )

    @classmethod
    def get_requests(cls, user, status_filter: str = None, search_query: str = None):
        return LegacyUserCoinSellingService.get_requests_queryset(
            user=user,
            status_filter=status_filter,
            search_query=search_query,
        )

