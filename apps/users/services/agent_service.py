"""
Agent Domain Business Logic Service.
Handles agent lifecycle, commission configs, coin quotas, and operator workflows.
"""
from django.db import transaction
from core.exceptions import ValidationException, EntityNotFoundException
from apps.users.repositories import AgentRepository, UserRepository
from apps.agents.services import AgentService as LegacyAgentService


class AgentService:
    """Service orchestrating agent operators and administrator actions."""

    @classmethod
    def create_agent(cls, admin_user, validated_data: dict):
        return LegacyAgentService.create_agent(admin_user=admin_user, validated_data=validated_data)

    @classmethod
    def update_agent(cls, admin_user, agent_id: int, validated_data: dict):
        return LegacyAgentService.update_agent(admin_user=admin_user, agent_id=agent_id, validated_data=validated_data)

    @classmethod
    def toggle_status(cls, admin_user, agent_id: int):
        return LegacyAgentService.toggle_agent_status(admin_user=admin_user, agent_id=agent_id)

    @classmethod
    def approve_coin_request(cls, admin_user, request_id: str, admin_notes: str = ""):
        from apps.agents.services import AgentCoinPurchaseService
        return AgentCoinPurchaseService.approve_request(request_id=request_id, admin_user=admin_user, admin_notes=admin_notes)

    @classmethod
    def reject_coin_request(cls, admin_user, request_id: str, admin_notes: str = ""):
        from apps.agents.services import AgentCoinPurchaseService
        return AgentCoinPurchaseService.reject_request(request_id=request_id, admin_user=admin_user, admin_notes=admin_notes)

