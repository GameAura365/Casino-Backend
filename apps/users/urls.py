"""
Users Domain URL Configuration.
Exposes clean endpoints for users, agents, and admin user operations.
"""
from django.urls import path
from .views import (
    UserLoginView,
    UserProfileView,
    UserChangePasswordView,
    SeamlessUserTokenView,
    UserGameActivityView,
    AgentAuthLoginView,
    AgentSelfProfileView,
    AgentAuthChangePasswordView,
    AgentUserListCreateView,
    AgentUserDetailUpdateView,
    AgentUserToggleStatusView,
    SeamlessAgentTokenView,
    AdminLoginView,
    AdminUserListView,
    AdminUserToggleStatusView,
    AdminAgentListCreateView,
    AdminAgentDetailUpdateView,
    AdminAgentToggleStatusView,
)

app_name = 'users'

urlpatterns = [
    # Player / User Endpoints
    path('login/', UserLoginView.as_view(), name='user-login'),
    path('profile/', UserProfileView.as_view(), name='user-profile'),
    path('change-password/', UserChangePasswordView.as_view(), name='user-change-password'),
    path('seamless-token/', SeamlessUserTokenView.as_view(), name='user-seamless-token'),
    path('game-activity/', UserGameActivityView.as_view(), name='user-game-activity'),

    # Agent Endpoints
    path('agent/login/', AgentAuthLoginView.as_view(), name='agent-login'),
    path('agent/profile/', AgentSelfProfileView.as_view(), name='agent-profile'),
    path('agent/change-password/', AgentAuthChangePasswordView.as_view(), name='agent-change-password'),
    path('agent/users/', AgentUserListCreateView.as_view(), name='agent-users-list-create'),
    path('agent/users/<int:user_id>/', AgentUserDetailUpdateView.as_view(), name='agent-user-detail'),
    path('agent/users/<int:user_id>/toggle-status/', AgentUserToggleStatusView.as_view(), name='agent-user-toggle-status'),
    path('agent/seamless-token/', SeamlessAgentTokenView.as_view(), name='agent-seamless-token'),

    # Admin Endpoints
    path('admin/login/', AdminLoginView.as_view(), name='admin-login'),
    path('admin/users/', AdminUserListView.as_view(), name='admin-users-list'),
    path('admin/users/<int:user_id>/toggle-status/', AdminUserToggleStatusView.as_view(), name='admin-user-toggle-status'),
    path('admin/agents/', AdminAgentListCreateView.as_view(), name='admin-agents-list-create'),
    path('admin/agents/<int:agent_id>/', AdminAgentDetailUpdateView.as_view(), name='admin-agent-detail'),
    path('admin/agents/<int:agent_id>/toggle-status/', AdminAgentToggleStatusView.as_view(), name='admin-agent-toggle-status'),
]

