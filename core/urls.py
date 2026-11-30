"""
URL configuration for core project - Coin-based Multiplayer Gaming Platform Backend.
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
    TokenVerifyView,
)
from apps.accounts.views import (
    AdminLoginView,
    AdminUserListView,
    AdminUserCreateView,
    AdminUserToggleStatusView,
    UserLoginView,
    SeamlessUserTokenView,
    UserRegistrationByAgentView,
    UserProfileView,
    UserChangePasswordView,
    UserForgotPasswordView,
    AgentPasswordResetRequestListView,
    AgentPasswordResetApproveView,
    AgentPasswordResetRejectView,
)
from apps.agents.views import (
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
    AgentCoinRequestListCreateView,
    AgentCoinRequestDetailView,
    AdminApproveCoinRequestView,
    AdminRejectCoinRequestView,
    AgentAuthLoginView,
    AgentAuthChangePasswordView,
    AgentAuthForgotPasswordView,
    AgentSelfProfileView,
    AgentAuthLogoutView,
    AgentUserListCreateView,
    AgentUserDetailUpdateView,
    AgentUserToggleStatusView,
    AgentDirectSendCoinsView,
    AgentUserCoinRequestsView,
    AgentApproveUserCoinRequestView,
    AgentRejectUserCoinRequestView,
    SeamlessAgentTokenView,
    AgentCommissionListView,
    AdminCommissionListView,
    AgentUserChangePasswordView,
)
from apps.wallets.views import (
    WalletBalanceView,
    UserCoinPurchaseRequestListCreateView,
    UserCoinSellingRequestListCreateView,
)
from apps.games.views.live_round_views import (
    AdminLiveRoundListView,
    AdminLiveRoundDeclareView,
)
from apps.notifications.views import (
    NotificationListView,
    NotificationUnreadCountView,
    NotificationMarkReadView,
)
from apps.rooms.views import (
    AdminMatchRoomListCreateView,
    AdminMatchRoomActionView,
    PublicHeroBannersView,
    AdminBannerListCreateView,
    AdminBannerDetailView,
)


def api_root_view(request):
    """
    Health check and platform status endpoint.
    """
    return JsonResponse({
        "status": "online",
        "platform": "Multiplayer Coin Gaming Backend API",
        "version": "2.0.0",
        "endpoints": {
            "admin": "/admin/",
            "auth": {
                "token_obtain": "/api/auth/token/",
                "token_refresh": "/api/auth/token/refresh/",
                "token_verify": "/api/auth/token/verify/",
            },
            "apps": {
                "accounts": "/api/accounts/",
                "agents": "/api/agents/",
                "wallets": "/api/wallets/",
                "transactions": "/api/transactions/",
                "games": "/api/games/",
                "rooms": "/api/rooms/",
                "game_sessions": "/api/game-sessions/",
                "notifications": "/api/notifications/",
            }
        }
    })


urlpatterns = [
    # Health check & Root API info
    path('', api_root_view, name='api-root'),
    path('api/health/', api_root_view, name='api-health'),

    # Django Admin
    path('admin/', admin.site.urls),

    # JWT Authentication Endpoints
    path('api/auth/token/', TokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('api/auth/token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('api/auth/token/verify/', TokenVerifyView.as_view(), name='token_verify'),

    # API Versioning (v1 and v2)
    path('api/v1/', include('config.api_v1_urls', namespace='v1')),
    path('api/v2/', include('config.api_v2_urls', namespace='v2')),

    # Domain Specific App Routes
    path('api/accounts/', include('apps.accounts.urls', namespace='accounts')),
    path('api/agents/', include('apps.agents.urls', namespace='agents')),
    path('api/wallets/', include('apps.wallets.urls', namespace='wallets')),
    path('api/transactions/', include('apps.transactions.urls', namespace='transactions')),
    path('api/games/', include('apps.games.urls', namespace='games')),
    path('api/rooms/', include('apps.rooms.urls', namespace='rooms')),
    path('api/game-sessions/', include('apps.game_sessions.urls', namespace='game_sessions')),
    path('api/notifications/', include('apps.notifications.urls', namespace='notifications')),

    # Admin Authentication & Management API Endpoints
    path('api/admin/login/', AdminLoginView.as_view(), name='admin-login-root'),
    path('api/admin/users/', AdminUserListView.as_view(), name='admin-users-list-root'),
    path('api/admin/users/create/', AdminUserCreateView.as_view(), name='admin-users-create-root'),
    path('api/admin/users/<int:user_id>/status/', AdminUserToggleStatusView.as_view(), name='admin-users-status-root'),
    path('api/admin/users/<int:user_id>/toggle-status/', AdminUserToggleStatusView.as_view(), name='admin-users-toggle-status-root'),
    path('api/admin/agents/', AdminAgentListCreateView.as_view(), name='admin-agents-list-root'),
    path('api/admin/agents/create/', AdminAgentCreateView.as_view(), name='admin-agents-create-root'),
    path('api/admin/agents/<int:agent_id>/', AdminAgentDetailUpdateView.as_view(), name='admin-agents-detail-root'),
    path('api/admin/agents/<int:agent_id>/update/', AdminAgentDetailUpdateView.as_view(), name='admin-agents-update-root'),
    path('api/admin/agents/<int:agent_id>/status/', AdminAgentToggleStatusView.as_view(), name='admin-agents-status-root'),
    path('api/admin/agents/<int:agent_id>/toggle-status/', AdminAgentToggleStatusView.as_view(), name='admin-agents-toggle-status-root'),
    path('api/admin/agents/<int:agent_id>/reset-password/', AdminAgentDirectResetPasswordView.as_view(), name='admin-agents-reset-password-root'),
    path('api/admin/agents/<int:agent_id>/users/', AdminAgentDownlineUsersListView.as_view(), name='admin-agents-users-list-root'),
    path('api/admin/agents/<str:agent_id>/users/', AdminAgentDownlineUsersListView.as_view(), name='admin-agents-users-list-str-root'),
    path('api/admin/agents/<int:agent_id>/downline/', AdminAgentDownlineUsersListView.as_view(), name='admin-agents-downline-users-root'),

    # Admin Agent Password Reset Requests API Endpoints
    path('api/admin/agent-password-requests/', AdminAgentPasswordRequestListView.as_view(), name='admin-agent-password-requests-list-root'),
    path('api/admin/agent-password-requests/<int:request_id>/', AdminAgentPasswordRequestDetailView.as_view(), name='admin-agent-password-requests-detail-root'),
    path('api/admin/agent-password-requests/<int:request_id>/approve/', AdminAgentPasswordRequestApproveView.as_view(), name='admin-agent-password-requests-approve-root'),
    path('api/admin/agent-password-requests/<int:request_id>/reject/', AdminAgentPasswordRequestRejectView.as_view(), name='admin-agent-password-requests-reject-root'),

    # Admin Agent Coin Purchase Requests API Endpoints
    path('api/admin/coin-requests/', AgentCoinRequestListCreateView.as_view(), name='admin-coin-requests-list-root'),
    path('api/admin/coin-requests/<str:request_id>/approve/', AdminApproveCoinRequestView.as_view(), name='admin-coin-requests-approve-root'),
    path('api/admin/coin-requests/<str:request_id>/approved/', AdminApproveCoinRequestView.as_view(), name='admin-coin-requests-approved-root'),
    path('api/admin/coin-requests/<str:request_id>/reject/', AdminRejectCoinRequestView.as_view(), name='admin-coin-requests-reject-root'),
    path('api/admin/coin-requests/<str:request_id>/rejected/', AdminRejectCoinRequestView.as_view(), name='admin-coin-requests-rejected-root'),
    path('api/admin/live-rounds/', AdminLiveRoundListView.as_view(), name='admin-live-rounds-list-root'),
    path('api/admin/live-rounds/declare/', AdminLiveRoundDeclareView.as_view(), name='admin-live-rounds-declare-root'),

    # Admin Match & Platform Rooms API Endpoints
    path('api/admin/rooms/', AdminMatchRoomListCreateView.as_view(), name='admin-rooms-list-create-root'),
    path('api/admin/rooms/<str:room_id>/simulate-join/', AdminMatchRoomActionView.as_view(), {'action': 'simulate-join'}, name='admin-rooms-simulate-join-root'),
    path('api/admin/rooms/<str:room_id>/reset-joined/', AdminMatchRoomActionView.as_view(), {'action': 'reset-joined'}, name='admin-rooms-reset-joined-root'),
    path('api/admin/rooms/<str:room_id>/', AdminMatchRoomActionView.as_view(), name='admin-rooms-action-root'),

    # Public User Hero Section Banners
    path('api/rooms/hero-banners/', PublicHeroBannersView.as_view(), name='public-hero-banners-root'),
    path('api/rooms/hero/', PublicHeroBannersView.as_view(), name='public-hero-banners-alias-root'),
    path('api/banners/hero/', PublicHeroBannersView.as_view(), name='banners-hero-alias-root'),

    # Admin CMS Banners Management Endpoints
    path('api/admin/banners/', AdminBannerListCreateView.as_view(), name='admin-banners-list-create-root'),
    path('api/admin/banners/<str:slot_id>/', AdminBannerDetailView.as_view(), name='admin-banners-detail-root'),
    path('api/banners/admin/', AdminBannerListCreateView.as_view(), name='banners-admin-list-create-alias'),
    path('api/banners/admin/<str:slot_id>/', AdminBannerDetailView.as_view(), name='banners-admin-detail-alias'),

    # Agent Authentication & Self Operations API Endpoints (/api/agent/...)
    path('api/agent/login/', AgentAuthLoginView.as_view(), name='agent-login-root'),
    path('api/agent/change-password/', AgentAuthChangePasswordView.as_view(), name='agent-change-password-root'),
    path('api/agent/forgot-password/', AgentAuthForgotPasswordView.as_view(), name='agent-forgot-password-root'),
    path('api/agent/profile/', AgentSelfProfileView.as_view(), name='agent-profile-root'),
    path('api/agent/me/', AgentSelfProfileView.as_view(), name='agent-me-root'),
    path('api/agent/logout/', AgentAuthLogoutView.as_view(), name='agent-logout-root'),
    path('api/agent/users/', AgentUserListCreateView.as_view(), name='agent-users-root'),
    path('api/agent/users/create/', AgentUserListCreateView.as_view(), name='agent-users-create-root'),
    path('api/agent/users/<int:user_id>/', AgentUserDetailUpdateView.as_view(), name='agent-user-detail-root'),
    path('api/agent/users/<int:user_id>/status/', AgentUserToggleStatusView.as_view(), name='agent-user-status-root'),
    path('api/agent/users/<int:user_id>/toggle-status/', AgentUserToggleStatusView.as_view(), name='agent-user-toggle-status-root'),
    path('api/agent/users/<int:user_id>/change-password/', AgentUserChangePasswordView.as_view(), name='agent-user-change-password-root'),
    path('api/agent/coin-requests/', AgentCoinRequestListCreateView.as_view(), name='agent-coin-requests-root'),
    path('api/agent/coin-requests/<str:request_id>/', AgentCoinRequestDetailView.as_view(), name='agent-coin-requests-detail-root'),
    path('api/agent/notifications/', NotificationListView.as_view(), name='agent-notifications-root'),
    path('api/agent/notifications/unread-count/', NotificationUnreadCountView.as_view(), name='agent-notifications-unread-count-root'),
    path('api/agent/notifications/<int:notification_id>/read/', NotificationMarkReadView.as_view(), name='agent-notifications-mark-read-root'),
    path('api/agent/password-requests/', AgentPasswordResetRequestListView.as_view(), name='agent-password-requests-root'),
    path('api/agent/password-requests/<int:request_id>/reset/', AgentPasswordResetApproveView.as_view(), name='agent-password-requests-reset-root'),
    path('api/agent/password-requests/<int:request_id>/reject/', AgentPasswordResetRejectView.as_view(), name='agent-password-requests-reject-root'),

    # Agent User Coin Management & Requests
    path('api/agent/users/<int:user_id>/send-coins/', AgentDirectSendCoinsView.as_view(), name='agent-user-send-coins-root'),
    path('api/agent/user-coin-requests/', AgentUserCoinRequestsView.as_view(), name='agent-user-coin-requests-root'),
    path('api/agent/user-coin-requests/<str:request_id>/approve/', AgentApproveUserCoinRequestView.as_view(), name='agent-user-coin-requests-approve-root'),
    path('api/agent/user-coin-requests/<str:request_id>/reject/', AgentRejectUserCoinRequestView.as_view(), name='agent-user-coin-requests-reject-root'),
    path('api/agent/seamless-token/', SeamlessAgentTokenView.as_view(), name='agent-seamless-token-root'),
    path('api/agent/commissions/', AgentCommissionListView.as_view(), name='agent-commissions-root'),
    path('api/admin/commissions/', AdminCommissionListView.as_view(), name='admin-commissions-root'),
    path('api/agent/wallet/balance/', WalletBalanceView.as_view(), name='agent-wallet-balance-root'),

    # User Authentication & Profile Endpoints (/api/user/...)
    path('api/user/login/', UserLoginView.as_view(), name='user-login-root'),
    path('api/user/seamless-token/', SeamlessUserTokenView.as_view(), name='user-seamless-token-root'),
    path('api/auth/seamless-token/', SeamlessUserTokenView.as_view(), name='auth-seamless-token-root'),
    path('api/users/login/', UserLoginView.as_view(), name='users-login-root'),
    path('api/auth/login/', UserLoginView.as_view(), name='auth-login-root'),
    path('api/user/change-password/', UserChangePasswordView.as_view(), name='user-change-password-root'),
    path('api/user/forgot-password/', UserForgotPasswordView.as_view(), name='user-forgot-password-root'),
    path('api/user/register/', UserRegistrationByAgentView.as_view(), name='user-register-root'),
    path('api/user/profile/', UserProfileView.as_view(), name='user-profile-root'),

    # User Coin Operations & Wallet Endpoints
    path('api/user/buy-coins/', UserCoinPurchaseRequestListCreateView.as_view(), name='user-buy-coins-root'),
    path('api/user/sell-coins/', UserCoinSellingRequestListCreateView.as_view(), name='user-sell-coins-root'),
    path('api/user/wallet/balance/', WalletBalanceView.as_view(), name='user-wallet-balance-root'),
]

# Static & Media routing in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
