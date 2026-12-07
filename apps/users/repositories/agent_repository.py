"""
Agent Database Access Repository.
Encapsulates all database queries and transactions for Agent entities and agent downline queries.
"""
from typing import Optional
from django.db.models import Q, QuerySet
from apps.users.models import User, AgentProfile, AgentCoinRequest, AgentPasswordResetRequest


class AgentRepository:
    """Repository for agent management, downlines, and operator requests."""

    @staticmethod
    def get_by_id(agent_id: int) -> Optional[User]:
        return User.objects.filter(id=agent_id, role=User.Role.AGENT).first()

    @staticmethod
    def get_by_code(agent_code: str) -> Optional[AgentProfile]:
        return AgentProfile.objects.filter(agent_code__iexact=str(agent_code).strip()).select_related('user').first()

    @staticmethod
    def get_profile(agent_user: User) -> Optional[AgentProfile]:
        return AgentProfile.objects.filter(user=agent_user).select_related('user').first()

    @staticmethod
    def get_by_user(agent_user: User) -> Optional[AgentProfile]:
        return AgentProfile.objects.filter(user=agent_user).select_related('user').first()

    @staticmethod
    def get_all_active() -> QuerySet[AgentProfile]:
        return AgentProfile.objects.filter(is_active=True, user__is_active=True).select_related('user').order_by('-created_at')

    @staticmethod
    def filter_agents(search: str = None, status: str = None) -> QuerySet[User]:
        qs = User.objects.filter(role=User.Role.AGENT).select_related('agent_profile')
        if status:
            qs = qs.filter(agent_profile__status__iexact=status)
        if search:
            s = search.strip()
            qs = qs.filter(
                Q(username__icontains=s) |
                Q(phone__icontains=s) |
                Q(name__icontains=s) |
                Q(agent_profile__agent_code__icontains=s)
            )
        return qs.order_by('-date_joined')

    @staticmethod
    def get_downline_players(agent_user: User, search: str = None) -> QuerySet[User]:
        qs = User.objects.filter(
            role=User.Role.USER,
            user_profile__agent=agent_user
        ).select_related('user_profile')
        if search:
            s = search.strip()
            qs = qs.filter(
                Q(username__icontains=s) |
                Q(phone__icontains=s) |
                Q(name__icontains=s)
            )
        return qs.order_by('-date_joined')

    @staticmethod
    def get_coin_requests(agent_user: User = None, status: str = None) -> QuerySet[AgentCoinRequest]:
        qs = AgentCoinRequest.objects.all().select_related('agent', 'agent__agent_profile')
        if agent_user and not agent_user.is_admin_role:
            qs = qs.filter(agent=agent_user)
        if status and status.lower() != 'all':
            qs = qs.filter(status__iexact=status)
        return qs.order_by('-created_at')

    @staticmethod
    def get_password_reset_requests(agent_user: User = None, status: str = None) -> QuerySet[AgentPasswordResetRequest]:
        qs = AgentPasswordResetRequest.objects.all().select_related('agent', 'agent__agent_profile')
        if agent_user and not agent_user.is_admin_role:
            qs = qs.filter(agent=agent_user)
        if status and status.lower() != 'all':
            qs = qs.filter(status__iexact=status)
        return qs.order_by('-created_at')

