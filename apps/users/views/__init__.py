"""
Users Domain Views Package.
"""
from .user_views import (
    UserLoginView,
    UserProfileView,
    UserChangePasswordView,
    SeamlessUserTokenView,
    UserGameActivityView,
)
from .agent_views import (
    AgentAuthLoginView,
    AgentSelfProfileView,
    AgentAuthChangePasswordView,
    AgentUserListCreateView,
    AgentUserDetailUpdateView,
    AgentUserToggleStatusView,
    SeamlessAgentTokenView,
)
from .admin_views import (
    AdminLoginView,
    AdminUserListView,
    AdminUserToggleStatusView,
    AdminAgentListCreateView,
    AdminAgentDetailUpdateView,
    AdminAgentToggleStatusView,
)

__all__ = [
    'UserLoginView',
    'UserProfileView',
    'UserChangePasswordView',
    'SeamlessUserTokenView',
    'UserGameActivityView',
    'AgentAuthLoginView',
    'AgentSelfProfileView',
    'AgentAuthChangePasswordView',
    'AgentUserListCreateView',
    'AgentUserDetailUpdateView',
    'AgentUserToggleStatusView',
    'SeamlessAgentTokenView',
    'AdminLoginView',
    'AdminUserListView',
    'AdminUserToggleStatusView',
    'AdminAgentListCreateView',
    'AdminAgentDetailUpdateView',
    'AdminAgentToggleStatusView',
]

