"""
URL routing configuration for the Agents app.
Includes routes for:
1. Admin management of Agents (Protected by IsAdminRole)
2. Agent self-service operations (Login, Profile)
3. Agent User Management (Creating users, searching, viewing, updating, activating/deactivating)
"""
from django.urls import path
from .views import (
    AdminAgentListCreateView,
    AdminAgentCreateView,
    AdminAgentDetailUpdateView,
    AdminAgentToggleStatusView,
    AdminAgentDirectResetPasswordView,
    AdminAgentDownlineUsersListView,
    AdminAgentPasswordRequestListView,
    AdminAgentPasswordRequestDetailView,
    AdminAgentPasswordRequestApproveView,
    AdminAgentPasswordRequestRejectView,
    AgentAuthLoginView,
    AgentLoginView,
    AgentAuthChangePasswordView,
    AgentAuthForgotPasswordView,
    AgentSelfProfileView,
    AgentAuthLogoutView,
    AgentUserListCreateView,
    AgentBulkUserCreateView,
    AgentUserDetailUpdateView,
    AgentUserToggleStatusView,
    AgentCoinRequestListCreateView,
    AgentCoinRequestDetailView,
    AdminApproveCoinRequestView,
    AdminRejectCoinRequestView,
    AgentDirectSendCoinsView,
    AgentUserCoinRequestsView,
    AgentApproveUserCoinRequestView,
    AgentRejectUserCoinRequestView,
    SeamlessAgentTokenView,
    AgentCommissionListView,
    AgentUserChangePasswordView,
)
from .support_views import (
    AgentSupportRequestListView,
    AgentSupportRequestStatusUpdateView,
    AgentToAdminSupportListCreateView,
)
from apps.accounts.views import (
    AgentPasswordResetRequestListView,
    AgentPasswordResetApproveView,
    AgentPasswordResetRejectView,
)
from apps.notifications.views import (
    NotificationListView,
    NotificationUnreadCountView,
    NotificationMarkReadView,
)

app_name = 'agents'

urlpatterns = [
    # ========================================================================
    # 1. Admin Management of Agents (Protected by IsAdminRole)
    # ========================================================================
    path('admin/', AdminAgentListCreateView.as_view(), name='admin-agent-list-create'),
    path('admin/create/', AdminAgentCreateView.as_view(), name='admin-agent-create'),
    path('admin/<int:agent_id>/', AdminAgentDetailUpdateView.as_view(), name='admin-agent-detail-update'),
    path('admin/<int:agent_id>/update/', AdminAgentDetailUpdateView.as_view(), name='admin-agent-update'),
    path('admin/<int:agent_id>/status/', AdminAgentToggleStatusView.as_view(), name='admin-agent-status'),
    path('admin/<int:agent_id>/toggle-status/', AdminAgentToggleStatusView.as_view(), name='admin-agent-toggle-status'),
    path('admin/<int:agent_id>/reset-password/', AdminAgentDirectResetPasswordView.as_view(), name='admin-agent-reset-password'),
    path('admin/<int:agent_id>/users/', AdminAgentDownlineUsersListView.as_view(), name='admin-agent-users-list'),
    path('admin/<int:agent_id>/downline/', AdminAgentDownlineUsersListView.as_view(), name='admin-agent-downline-list'),

    # Admin Agent Password Reset Requests
    path('admin/password-requests/', AdminAgentPasswordRequestListView.as_view(), name='admin-agent-password-requests-list'),
    path('admin/password-requests/<int:request_id>/', AdminAgentPasswordRequestDetailView.as_view(), name='admin-agent-password-requests-detail'),
    path('admin/password-requests/<int:request_id>/approve/', AdminAgentPasswordRequestApproveView.as_view(), name='admin-agent-password-requests-approve'),
    path('admin/password-requests/<int:request_id>/reject/', AdminAgentPasswordRequestRejectView.as_view(), name='admin-agent-password-requests-reject'),

    # ========================================================================
    # 2. Agent Authentication, Password Reset & Profile (Protected by IsAgentRole/AllowAny)
    # ========================================================================
    path('login/', AgentAuthLoginView.as_view(), name='agent-login'),
    path('change-password/', AgentAuthChangePasswordView.as_view(), name='agent-change-password'),
    path('forgot-password/', AgentAuthForgotPasswordView.as_view(), name='agent-forgot-password'),
    path('profile/', AgentSelfProfileView.as_view(), name='agent-profile'),
    path('me/', AgentSelfProfileView.as_view(), name='agent-self-profile'),
    path('logout/', AgentAuthLogoutView.as_view(), name='agent-logout'),

    # ========================================================================
    # 3. Agent User Management Module (Strictly Isolated by Agent)
    # ========================================================================
    # 3.1 List all users & Search by name/phone/email, or Create single user
    path('users/', AgentUserListCreateView.as_view(), name='agent-users-list-create'),

    # 3.2 Bulk Create Multiple Users
    path('users/bulk-create/', AgentBulkUserCreateView.as_view(), name='agent-users-bulk-create'),

    # 3.3 Individual User Details (GET) & Permitted Details Update (PATCH/PUT)
    path('users/<int:user_id>/', AgentUserDetailUpdateView.as_view(), name='agent-user-detail-update'),

    # 3.4 Activate or Deactivate User according to Admin Policy
    path('users/<int:user_id>/status/', AgentUserToggleStatusView.as_view(), name='agent-user-status'),
    path('users/<int:user_id>/toggle-status/', AgentUserToggleStatusView.as_view(), name='agent-user-toggle-status'),
    path('users/<int:user_id>/change-password/', AgentUserChangePasswordView.as_view(), name='agent-user-change-password'),

    # Backward-compatible aliases for my-users/
    path('my-users/', AgentUserListCreateView.as_view(), name='agent-my-users'),
    path('my-users/<int:user_id>/', AgentUserDetailUpdateView.as_view(), name='agent-my-user-detail'),

    # ========================================================================
    # 4. Agent Password Reset Requests Management Module
    # ========================================================================
    path('password-requests/', AgentPasswordResetRequestListView.as_view(), name='agent-password-requests-list'),
    path('password-requests/<int:request_id>/reset/', AgentPasswordResetApproveView.as_view(), name='agent-password-requests-reset'),
    path('password-requests/<int:request_id>/reject/', AgentPasswordResetRejectView.as_view(), name='agent-password-requests-reject'),

    # ========================================================================
    # 5. Agent Real-Time Notifications Module
    # ========================================================================
    path('notifications/', NotificationListView.as_view(), name='agent-notifications-list'),
    path('notifications/unread-count/', NotificationUnreadCountView.as_view(), name='agent-notifications-unread-count'),
    path('notifications/<int:notification_id>/read/', NotificationMarkReadView.as_view(), name='agent-notifications-mark-read'),

    # ========================================================================
    # 6. Agent Coin Purchase Module (Business Flow 1 - 8)
    # ========================================================================
    # 4.1 Submit coin purchase request (Agent) / View requests list (Admin/Agent)
    path('coin-requests/', AgentCoinRequestListCreateView.as_view(), name='agent-coin-requests-list-create'),

    # 4.2 View individual coin request details
    path('coin-requests/<str:request_id>/', AgentCoinRequestDetailView.as_view(), name='agent-coin-request-detail'),

    # 4.3 Admin approves request (Credits coins, writes ledger entry, notifies agent)
    path('coin-requests/<str:request_id>/approve/', AdminApproveCoinRequestView.as_view(), name='admin-approve-coin-request'),
    path('coin-requests/<str:request_id>/approved/', AdminApproveCoinRequestView.as_view(), name='admin-approve-coin-request-alias'),

    # 4.4 Admin rejects request (No coins credited, records reason, notifies agent)
    path('coin-requests/<str:request_id>/reject/', AdminRejectCoinRequestView.as_view(), name='admin-reject-coin-request'),
    path('coin-requests/<str:request_id>/rejected/', AdminRejectCoinRequestView.as_view(), name='admin-reject-coin-request-alias'),
    # ========================================================================
    # 7. Agent User Coin Operations & Requests
    # ========================================================================
    # 7.1 Direct send coins to downline user
    path('users/<int:user_id>/send-coins/', AgentDirectSendCoinsView.as_view(), name='agent-user-send-coins'),

    # 7.2 Unified User Coin Requests (Buy & Sell requests from downline players)
    path('user-coin-requests/', AgentUserCoinRequestsView.as_view(), name='agent-user-coin-requests-list'),
    path('user-coin-requests/<str:request_id>/approve/', AgentApproveUserCoinRequestView.as_view(), name='agent-user-coin-requests-approve'),
    path('user-coin-requests/<str:request_id>/reject/', AgentRejectUserCoinRequestView.as_view(), name='agent-user-coin-requests-reject'),

    # 7.3 Seamless Token Recovery for Active Agent Sessions
    path('seamless-token/', SeamlessAgentTokenView.as_view(), name='agent-seamless-token'),

    # 7.4 Agent Commission Earnings Report (Per-User & Per-Game)
    path('commissions/', AgentCommissionListView.as_view(), name='agent-commissions'),

    # 7.5 Agent Support Requests from Downline Users & Agent-to-Admin Support
    path('support-requests/', AgentSupportRequestListView.as_view(), name='agent-support-requests'),
    path('support-requests/<str:ticket_id>/status/', AgentSupportRequestStatusUpdateView.as_view(), name='agent-support-request-status'),
    path('admin-support-requests/', AgentToAdminSupportListCreateView.as_view(), name='agent-to-admin-support-requests'),
]
