"""
URL routing configuration for the Accounts & Authentication app.
"""
from django.urls import path
from .views import (
    UserRegistrationByAgentView,
    AgentRegistrationByAdminView,
    UserLoginView,
    AgentLoginView,
    AdminLoginView,
    CustomTokenRefreshView,
    LogoutView,
    UserProfileView,
    SelfPasswordChangeView,
    AgentChangeUserPasswordView,
    AdminChangeAgentPasswordView,
    AgentManagedUsersListView,
    UserChangePasswordView,
    UserForgotPasswordView,
    AgentPasswordResetRequestListView,
    AgentPasswordResetApproveView,
    AgentPasswordResetRejectView,
)

app_name = 'accounts'

urlpatterns = [
    # 1. Registration Endpoints
    path('register/user/', UserRegistrationByAgentView.as_view(), name='user-register-by-agent'),
    path('register/agent/', AgentRegistrationByAdminView.as_view(), name='agent-register-by-admin'),

    # 2. Login Endpoints (Role Specific)
    path('login/user/', UserLoginView.as_view(), name='login-user'),
    path('login/agent/', AgentLoginView.as_view(), name='login-agent'),
    path('login/admin/', AdminLoginView.as_view(), name='login-admin'),

    # 3. JWT Token Refresh & Logout
    path('token/refresh/', CustomTokenRefreshView.as_view(), name='token-refresh'),
    path('logout/', LogoutView.as_view(), name='logout'),

    # 4. Profile Management (Strictly restricted to own profile)
    path('profile/', UserProfileView.as_view(), name='profile-detail-update'),

    # 5. Password Management & Reset Requests
    path('password/change/', SelfPasswordChangeView.as_view(), name='self-password-change'),
    path('change-password/', UserChangePasswordView.as_view(), name='user-change-password'),
    path('forgot-password/', UserForgotPasswordView.as_view(), name='user-forgot-password'),
    path('password-requests/', AgentPasswordResetRequestListView.as_view(), name='agent-password-requests-list'),
    path('password-requests/<int:request_id>/reset/', AgentPasswordResetApproveView.as_view(), name='agent-password-requests-reset'),
    path('password-requests/<int:request_id>/reject/', AgentPasswordResetRejectView.as_view(), name='agent-password-requests-reject'),
    path('users/<int:user_id>/change-password/', AgentChangeUserPasswordView.as_view(), name='agent-change-user-password'),
    path('agents/<int:agent_id>/change-password/', AdminChangeAgentPasswordView.as_view(), name='admin-change-agent-password'),

    # 6. Agent User Management (List users registered under agent)
    path('my-users/', AgentManagedUsersListView.as_view(), name='agent-my-users'),
]
