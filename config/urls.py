"""
Config URLs - Master Routing Configuration for Gaming Backend.
Supports:
1. Versioned API routes (/api/v1/ and /api/v2/)
2. Full backward compatibility for active web frontends (/api/user/..., /api/agent/..., /api/admin/...)
3. Django Admin and Health Check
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

# Views for top-level direct routing (used by User, Agent, and Admin React/Vite frontends)
from apps.accounts.views import (
    AdminLoginView,
    CasinoManagerLoginView,
    AdminManagerListCreateView,
    AdminManagerStatusView,
    AdminChangePasswordView,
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
    AgentCommissionListView,
    AdminCommissionListView,
    AgentUserChangePasswordView,
)
from apps.agents.support_views import (
    UserSupportRequestListCreateView,
    AgentSupportRequestListView,
    AgentSupportRequestStatusUpdateView,
    AgentToAdminSupportListCreateView,
    AdminSupportRequestListView,
    AdminSupportRequestStatusUpdateView,
)
from apps.users.views import SeamlessAgentTokenView, UserGameActivityView
from apps.wallets.views import (
    WalletBalanceView,
    UserCoinPurchaseRequestListCreateView,
    UserCoinSellingRequestListCreateView,
)
from apps.notifications.views import (
    NotificationListView,
    NotificationUnreadCountView,
    NotificationMarkReadView,
    NotificationMarkAllReadView,
    NotificationDeleteView,
)
from apps.rooms.views import (
    AdminMatchRoomListCreateView,
    AdminMatchRoomActionView,
    PublicHeroBannersView,
    AdminBannerListCreateView,
    AdminBannerDetailView,
)
from apps.games.rummy.views import (
    RummyJoinRoomView,
    RummyStartGameView,
    RummyDrawCardView,
    RummyDiscardCardView,
    RummyDeclareGameView,
    RummyDropGameView,
    RummyGameStatusView,
    RummyGameResultView,
    RummyWalletBalanceView,
    RummyWalletHistoryView,
)
from apps.games.views.live_round_views import (
    AdminLiveRoundListView,
    AdminLiveRoundDeclareView,
)
from config.api_discovery import build_api_discovery_urlpatterns
from apps.games.views.admin_casino_views import (
    AdminCasinoRoomListView,
    AdminCasinoRoomDetailView,
    AdminCasinoRoundListView,
    AdminCasinoRoomDeclareView,
    AdminCasinoTransactionListView,
    AdminCasinoAnalyticsView,
    AdminCasinoLiveStateView,
    CasinoManagerGameListView,
    CasinoManagerGameLimitsView,
    CasinoManagerGameToggleStatusView,
    CasinoManagerRoomListView,
    CasinoManagerLiveEnginesView,
    CasinoManagerLiveEngineDeclareView,
)


def api_root_view(request):
    """Platform health check and discovery endpoint."""
    from django.db import InterfaceError, OperationalError, close_old_connections, connection

    db_status = "connected"
    try:
        connection.ensure_connection()
    except (OperationalError, InterfaceError):
        close_old_connections()
        db_status = "unavailable"

    return JsonResponse({
        "status": "online",
        "database": db_status,
        "platform": "Multiplayer Coin Gaming Backend",
        "architecture": "Modular Monolith (Clean Architecture)",
        "version": "2.0.0",
        "versions": {
            "v1": "/api/v1/",
            "v2": "/api/v2/",
        },
        "portals": {
            "admin": "/admin/",
            "health": "/api/health/",
            "api_index": "/api/",
        }
    })


urlpatterns = [
    # Health Check & Root Discovery
    path('', api_root_view, name='api-root'),
    path('api/health/', api_root_view, name='api-health'),
    *build_api_discovery_urlpatterns(),

    # Django Admin Portal
    path('admin/', admin.site.urls),

    # JWT Authentication Endpoints (with and without trailing slash for POST clients)
    path('api/auth/token', TokenObtainPairView.as_view(), name='token_obtain_pair_noslash'),
    path('api/auth/token/', TokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('api/auth/token/refresh', TokenRefreshView.as_view(), name='token_refresh_noslash'),
    path('api/auth/token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('api/auth/token/verify', TokenVerifyView.as_view(), name='token_verify_noslash'),
    path('api/auth/token/verify/', TokenVerifyView.as_view(), name='token_verify'),

    # ========================================================================
    # Versioned API Routing (Rule 12: api/v1/ and api/v2/)
    # ========================================================================
    path('api/v1/', include('config.api_v1_urls', namespace='v1')),
    path('api/v2/', include('config.api_v2_urls', namespace='v2')),

    # ========================================================================
    # Real Money Rummy APIs (Direct & Namespaced)
    # ========================================================================
    path('api/rummy/', include('apps.games.rummy.urls', namespace='direct-rummy')),
    path('api/rooms/join', RummyJoinRoomView.as_view(), name='rummy-rooms-join-noslash'),
    path('api/rooms/join/', RummyJoinRoomView.as_view(), name='rummy-rooms-join'),
    path('api/game/start', RummyStartGameView.as_view(), name='rummy-game-start-noslash'),
    path('api/game/start/', RummyStartGameView.as_view(), name='rummy-game-start'),
    path('api/game/draw-card', RummyDrawCardView.as_view(), name='rummy-game-draw-noslash'),
    path('api/game/draw-card/', RummyDrawCardView.as_view(), name='rummy-game-draw'),
    path('api/game/discard-card', RummyDiscardCardView.as_view(), name='rummy-game-discard-noslash'),
    path('api/game/discard-card/', RummyDiscardCardView.as_view(), name='rummy-game-discard'),
    path('api/game/declare', RummyDeclareGameView.as_view(), name='rummy-game-declare-noslash'),
    path('api/game/declare/', RummyDeclareGameView.as_view(), name='rummy-game-declare'),
    path('api/game/drop', RummyDropGameView.as_view(), name='rummy-game-drop-noslash'),
    path('api/game/drop/', RummyDropGameView.as_view(), name='rummy-game-drop'),
    path('api/game/status', RummyGameStatusView.as_view(), name='rummy-game-status-noslash'),
    path('api/game/status/', RummyGameStatusView.as_view(), name='rummy-game-status'),
    path('api/game/result', RummyGameResultView.as_view(), name='rummy-game-result-noslash'),
    path('api/game/result/', RummyGameResultView.as_view(), name='rummy-game-result'),
    path('api/wallet/balance', RummyWalletBalanceView.as_view(), name='rummy-wallet-balance-noslash'),
    path('api/wallet/balance/', RummyWalletBalanceView.as_view(), name='rummy-wallet-balance'),
    path('api/wallet/history', RummyWalletHistoryView.as_view(), name='rummy-wallet-history-noslash'),
    path('api/wallet/history/', RummyWalletHistoryView.as_view(), name='rummy-wallet-history'),

    # ========================================================================
    # Direct Andhra Bhar Game Endpoints
    # ========================================================================
    path('api/game/', include('apps.games.andhra_bhar.urls', namespace='direct-game')),

    # ========================================================================
    # Direct Lucky 7 Dice Game Endpoints
    # ========================================================================
    path('api/lucky7/', include('apps.games.lucky_7.urls', namespace='direct-lucky7')),

    # ========================================================================
    # Direct Satta Matka Endpoints
    # ========================================================================
    path('api/matka/', include('apps.games.matka.urls')),

    # ========================================================================
    # Direct Enterprise Teen Patti Endpoints
    # ========================================================================
    path('api/teenpatti/', include('apps.games.teenpatti.urls', namespace='direct-teenpatti')),

    # ========================================================================
    # Modular Monolith Legacy Aliases (Rule 16 & 17: Zero Business Breaking)
    # ========================================================================
    path('api/accounts/', include('apps.accounts.urls', namespace='legacy-accounts')),
    # Shadow the legacy agent seamless-token route with the authenticated view.
    path(
        'api/agents/seamless-token/',
        SeamlessAgentTokenView.as_view(),
        name='agent-seamless-token-legacy-secure',
    ),
    path('api/agents/', include('apps.agents.urls', namespace='legacy-agents')),
    path('api/wallets/', include('apps.wallets.urls', namespace='legacy-wallets')),
    path('api/transactions/', include('apps.transactions.urls', namespace='legacy-transactions')),
    path('api/games/', include('apps.games.urls', namespace='legacy-games')),
    path('api/rooms/', include('apps.rooms.urls', namespace='legacy-rooms')),
    path('api/game-sessions/', include('apps.game_sessions.urls', namespace='legacy-game-sessions')),
    path('api/notifications/', include('apps.notifications.urls', namespace='legacy-notifications')),

    # Admin Management Endpoints
    path('api/admin/login', AdminLoginView.as_view(), name='admin-login-noslash'),
    path('api/admin/login/', AdminLoginView.as_view(), name='admin-login-direct'),
    path('api/casino-manager/login', CasinoManagerLoginView.as_view(), name='casino-manager-login-noslash'),
    path('api/casino-manager/login/', CasinoManagerLoginView.as_view(), name='casino-manager-login-direct'),
    path('api/casino-manager/games/', CasinoManagerGameListView.as_view(), name='casino-manager-games-list'),
    path('api/casino-manager/games/<str:game_id_or_slug>/limits/', CasinoManagerGameLimitsView.as_view(), name='casino-manager-game-limits'),
    path('api/casino-manager/games/<str:game_id_or_slug>/toggle-status/', CasinoManagerGameToggleStatusView.as_view(), name='casino-manager-game-toggle-status'),
    path('api/casino-manager/rooms/', CasinoManagerRoomListView.as_view(), name='casino-manager-rooms-list'),
    path('api/casino-manager/live-engines/', CasinoManagerLiveEnginesView.as_view(), name='casino-manager-live-engines'),
    path('api/casino-manager/live-engines/<str:game_slug>/declare/', CasinoManagerLiveEngineDeclareView.as_view(), name='casino-manager-live-engine-declare'),
    path('api/admin/managers/', AdminManagerListCreateView.as_view(), name='admin-managers-list-create'),
    path('api/admin/managers/<str:manager_id>/status/', AdminManagerStatusView.as_view(), name='admin-managers-status'),
    path('api/admin/change-password/', AdminChangePasswordView.as_view(), name='admin-change-password-direct'),
    path('api/admin/users/', AdminUserListView.as_view(), name='admin-users-list-direct'),
    path('api/admin/users/create/', AdminUserCreateView.as_view(), name='admin-users-create-direct'),
    path('api/admin/users/<int:user_id>/status/', AdminUserToggleStatusView.as_view(), name='admin-users-status-direct'),
    path('api/admin/users/<int:user_id>/toggle-status/', AdminUserToggleStatusView.as_view(), name='admin-users-toggle-status-direct'),
    path('api/admin/agents/', AdminAgentListCreateView.as_view(), name='admin-agents-list-direct'),
    path('api/admin/agents/create/', AdminAgentCreateView.as_view(), name='admin-agents-create-direct'),
    path('api/admin/agents/<int:agent_id>/', AdminAgentDetailUpdateView.as_view(), name='admin-agents-detail-direct'),
    path('api/admin/agents/<int:agent_id>/update/', AdminAgentDetailUpdateView.as_view(), name='admin-agents-update-direct'),
    path('api/admin/agents/<int:agent_id>/status/', AdminAgentToggleStatusView.as_view(), name='admin-agents-status-direct'),
    path('api/admin/agents/<int:agent_id>/toggle-status/', AdminAgentToggleStatusView.as_view(), name='admin-agents-toggle-status-direct'),
    path('api/admin/agents/<int:agent_id>/reset-password/', AdminAgentDirectResetPasswordView.as_view(), name='admin-agents-reset-password-direct'),
    path('api/admin/agents/<int:agent_id>/users/', AdminAgentDownlineUsersListView.as_view(), name='admin-agents-users-list-direct'),
    path('api/admin/agents/<str:agent_id>/users/', AdminAgentDownlineUsersListView.as_view(), name='admin-agents-users-list-str-direct'),
    path('api/admin/agents/<int:agent_id>/downline/', AdminAgentDownlineUsersListView.as_view(), name='admin-agents-downline-users-direct'),

    # Admin Password Requests & Coin Requests
    path('api/admin/agent-password-requests/', AdminAgentPasswordRequestListView.as_view(), name='admin-agent-password-requests-direct'),
    path('api/admin/agent-password-requests/<int:request_id>/', AdminAgentPasswordRequestDetailView.as_view(), name='admin-agent-password-request-detail-direct'),
    path('api/admin/agent-password-requests/<int:request_id>/approve/', AdminAgentPasswordRequestApproveView.as_view(), name='admin-agent-password-request-approve-direct'),
    path('api/admin/agent-password-requests/<int:request_id>/reject/', AdminAgentPasswordRequestRejectView.as_view(), name='admin-agent-password-request-reject-direct'),
    path('api/admin/coin-requests/', AgentCoinRequestListCreateView.as_view(), name='admin-coin-requests-list-direct'),
    path('api/admin/coin-requests/<str:request_id>/approve/', AdminApproveCoinRequestView.as_view(), name='admin-coin-requests-approve-direct'),
    path('api/admin/coin-requests/<str:request_id>/approved/', AdminApproveCoinRequestView.as_view(), name='admin-coin-requests-approved-direct'),
    path('api/admin/coin-requests/<str:request_id>/reject/', AdminRejectCoinRequestView.as_view(), name='admin-coin-requests-reject-direct'),
    path('api/admin/coin-requests/<str:request_id>/rejected/', AdminRejectCoinRequestView.as_view(), name='admin-coin-requests-rejected-direct'),

    # Admin Rooms & Banners
    path('api/admin/rooms/', AdminMatchRoomListCreateView.as_view(), name='admin-rooms-list-create-direct'),
    path('api/admin/rooms/<str:room_id>/simulate-join/', AdminMatchRoomActionView.as_view(), {'action': 'simulate-join'}, name='admin-rooms-simulate-join-direct'),
    path('api/admin/rooms/<str:room_id>/reset-joined/', AdminMatchRoomActionView.as_view(), {'action': 'reset-joined'}, name='admin-rooms-reset-joined-direct'),
    path('api/admin/rooms/<str:room_id>/', AdminMatchRoomActionView.as_view(), name='admin-rooms-action-direct'),
    path('api/admin/live-rounds/', AdminLiveRoundListView.as_view(), name='admin-live-rounds-list'),
    path('api/admin/live-rounds/declare/', AdminLiveRoundDeclareView.as_view(), name='admin-live-rounds-declare'),
    path('api/admin/casino/rooms/', AdminCasinoRoomListView.as_view(), name='admin-casino-rooms-list'),
    path('api/admin/casino/rooms/<str:game_type>/<str:room_id>/', AdminCasinoRoomDetailView.as_view(), name='admin-casino-room-detail'),
    path('api/admin/casino/rooms/<str:game_type>/<str:room_id>/declare/', AdminCasinoRoomDeclareView.as_view(), name='admin-casino-room-declare'),
    path('api/admin/casino/rounds/', AdminCasinoRoundListView.as_view(), name='admin-casino-rounds-list'),
    path('api/admin/casino/transactions/', AdminCasinoTransactionListView.as_view(), name='admin-casino-transactions-list'),
    path('api/admin/casino/analytics/', AdminCasinoAnalyticsView.as_view(), name='admin-casino-analytics'),
    path('api/admin/casino/live-state/', AdminCasinoLiveStateView.as_view(), name='admin-casino-live-state'),
    path('api/rooms/hero-banners/', PublicHeroBannersView.as_view(), name='public-hero-banners-direct'),
    path('api/rooms/hero/', PublicHeroBannersView.as_view(), name='public-hero-banners-alias-direct'),
    path('api/banners/hero/', PublicHeroBannersView.as_view(), name='banners-hero-alias-direct'),
    path('api/admin/banners/', AdminBannerListCreateView.as_view(), name='admin-banners-list-create-direct'),
    path('api/admin/banners/<str:slot_id>/', AdminBannerDetailView.as_view(), name='admin-banners-detail-direct'),
    path('api/banners/admin/', AdminBannerListCreateView.as_view(), name='banners-admin-list-create-alias-direct'),
    path('api/banners/admin/<str:slot_id>/', AdminBannerDetailView.as_view(), name='banners-admin-detail-alias-direct'),

    # Agent Authentication & Self Operations (/api/agent/...)
    path('api/agent/login', AgentAuthLoginView.as_view(), name='agent-login-noslash'),
    path('api/agent/login/', AgentAuthLoginView.as_view(), name='agent-login-direct'),
    path('api/agent/change-password/', AgentAuthChangePasswordView.as_view(), name='agent-change-password-direct'),
    path('api/agent/forgot-password/', AgentAuthForgotPasswordView.as_view(), name='agent-forgot-password-direct'),
    path('api/agent/profile/', AgentSelfProfileView.as_view(), name='agent-profile-direct'),
    path('api/agent/me/', AgentSelfProfileView.as_view(), name='agent-me-direct'),
    path('api/agent/logout/', AgentAuthLogoutView.as_view(), name='agent-logout-direct'),
    path('api/agent/users/', AgentUserListCreateView.as_view(), name='agent-users-direct'),
    path('api/agent/users/create/', AgentUserListCreateView.as_view(), name='agent-users-create-direct'),
    path('api/agent/users/<int:user_id>/', AgentUserDetailUpdateView.as_view(), name='agent-user-detail-direct'),
    path('api/agent/users/<int:user_id>/status/', AgentUserToggleStatusView.as_view(), name='agent-user-status-direct'),
    path('api/agent/users/<int:user_id>/toggle-status/', AgentUserToggleStatusView.as_view(), name='agent-user-toggle-status-direct'),
    path('api/agent/users/<int:user_id>/change-password/', AgentUserChangePasswordView.as_view(), name='agent-user-change-password-direct'),
    path('api/agent/coin-requests/', AgentCoinRequestListCreateView.as_view(), name='agent-coin-requests-direct'),
    path('api/agent/coin-requests/<str:request_id>/', AgentCoinRequestDetailView.as_view(), name='agent-coin-requests-detail-direct'),
    path('api/agent/notifications/', NotificationListView.as_view(), name='agent-notifications-direct'),
    path('api/agent/notifications/unread-count/', NotificationUnreadCountView.as_view(), name='agent-notifications-unread-count-direct'),
    path('api/agent/notifications/<int:notification_id>/read/', NotificationMarkReadView.as_view(), name='agent-notifications-mark-read-direct'),
    path('api/agent/notifications/mark-all-read/', NotificationMarkAllReadView.as_view(), name='agent-notifications-mark-all-read-direct'),
    path('api/agent/notifications/<int:notification_id>/', NotificationDeleteView.as_view(), name='agent-notifications-delete-direct'),
    path('api/admin/notifications/', NotificationListView.as_view(), name='admin-notifications-direct'),
    path('api/admin/notifications/unread-count/', NotificationUnreadCountView.as_view(), name='admin-notifications-unread-count-direct'),
    path('api/admin/notifications/<int:notification_id>/read/', NotificationMarkReadView.as_view(), name='admin-notifications-mark-read-direct'),
    path('api/admin/notifications/mark-all-read/', NotificationMarkAllReadView.as_view(), name='admin-notifications-mark-all-read-direct'),
    path('api/admin/notifications/<int:notification_id>/', NotificationDeleteView.as_view(), name='admin-notifications-delete-direct'),
    path('api/agent/password-requests/', AgentPasswordResetRequestListView.as_view(), name='agent-password-requests-direct'),
    path('api/agent/password-requests/<int:request_id>/reset/', AgentPasswordResetApproveView.as_view(), name='agent-password-requests-reset-direct'),
    path('api/agent/password-requests/<int:request_id>/reject/', AgentPasswordResetRejectView.as_view(), name='agent-password-requests-reject-direct'),
    path('api/agent/users/<int:user_id>/send-coins/', AgentDirectSendCoinsView.as_view(), name='agent-user-send-coins-direct'),
    path('api/agent/user-coin-requests/', AgentUserCoinRequestsView.as_view(), name='agent-user-coin-requests-direct'),
    path('api/agent/user-coin-requests/<str:request_id>/approve/', AgentApproveUserCoinRequestView.as_view(), name='agent-user-coin-requests-approve-direct'),
    path('api/agent/user-coin-requests/<str:request_id>/reject/', AgentRejectUserCoinRequestView.as_view(), name='agent-user-coin-requests-reject-direct'),
    path('api/agent/seamless-token/', SeamlessAgentTokenView.as_view(), name='agent-seamless-token-direct'),
    path('api/agent/commissions/', AgentCommissionListView.as_view(), name='agent-commissions-direct'),
    path('api/agent/support-requests/', AgentSupportRequestListView.as_view(), name='agent-support-requests-direct'),
    path('api/agent/support-requests/<str:ticket_id>/status/', AgentSupportRequestStatusUpdateView.as_view(), name='agent-support-request-status-direct'),
    path('api/agent/admin-support-requests/', AgentToAdminSupportListCreateView.as_view(), name='agent-to-admin-support-requests-direct'),
    path('api/admin/support-requests/', AdminSupportRequestListView.as_view(), name='admin-support-requests-direct'),
    path('api/admin/support-requests/<str:ticket_id>/status/', AdminSupportRequestStatusUpdateView.as_view(), name='admin-support-request-status-direct'),
    path('api/admin/commissions/', AdminCommissionListView.as_view(), name='admin-commissions-direct'),
    path('api/agent/wallet/balance/', WalletBalanceView.as_view(), name='agent-wallet-balance-direct'),

    # User Authentication & Profile Endpoints (/api/user/...)
    path('api/sports/', include('apps.sports.urls')),
    path('api/user/login', UserLoginView.as_view(), name='user-login-noslash'),
    path('api/user/login/', UserLoginView.as_view(), name='user-login-direct'),
    path('api/user/seamless-token/', SeamlessUserTokenView.as_view(), name='user-seamless-token-direct'),
    path('api/auth/seamless-token/', SeamlessUserTokenView.as_view(), name='auth-seamless-token-direct'),
    path('api/users/login', UserLoginView.as_view(), name='users-login-noslash'),
    path('api/users/login/', UserLoginView.as_view(), name='users-login-direct'),
    path('api/auth/login', UserLoginView.as_view(), name='auth-login-noslash'),
    path('api/auth/login/', UserLoginView.as_view(), name='auth-login-direct'),
    path('api/user/change-password/', UserChangePasswordView.as_view(), name='user-change-password-direct'),
    path('api/user/forgot-password/', UserForgotPasswordView.as_view(), name='user-forgot-password-direct'),
    path('api/user/register/', UserRegistrationByAgentView.as_view(), name='user-register-direct'),
    path('api/user/profile/', UserProfileView.as_view(), name='user-profile-direct'),
    path('api/user/buy-coins/', UserCoinPurchaseRequestListCreateView.as_view(), name='user-buy-coins-direct'),
    path('api/user/sell-coins/', UserCoinSellingRequestListCreateView.as_view(), name='user-sell-coins-direct'),
    path('api/user/wallet/balance/', WalletBalanceView.as_view(), name='user-wallet-balance-direct'),
    path('api/user/game-activity/', UserGameActivityView.as_view(), name='user-game-activity-direct'),
    path('api/user/support-requests/', UserSupportRequestListCreateView.as_view(), name='user-support-requests-direct'),
]

# Static & Media routing in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

