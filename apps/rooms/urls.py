from django.urls import path
from .views import (
    AdminGameRoomDetailView,
    AdminGameRoomListCreateView,
    AdminGameRoomPlayerRemoveView,
    AdminGameRoomPlayersView,
    AdminGameRoomToggleStatusView,
    AdminMatchRoomActionView,
    AdminMatchRoomListCreateView,
    AdminBannerListCreateView,
    AdminBannerDetailView,
    PublicScheduledRoomListView,
    PublicScheduledRoomOpenCheckView,
    PublicGameRoomDetailView,
    PublicGameRoomListView,
    PublicHeroBannersView,
    RoomCancelView,
    RoomDetailView,
    RoomJoinView,
    RoomLeaveView,
    RoomListCreateView,
    RoomReadyToggleView,
    RoomStartView,
    UserAvailableGamesView,
    UserAvailableRoomsView,
    UserCurrentActiveRoomView,
    UserGameRoomDetailView,
    UserJoinGameRoomView,
    UserLeaveGameRoomView,
    UserRoomHistoryView,
    UserStartGameRoomView,
)

app_name = 'rooms'

urlpatterns = [
    # ========================================================================
    # User Game Room Module Endpoints
    # ========================================================================
    # 1. User views available games
    path('user/games/', UserAvailableGamesView.as_view(), name='user-available-games'),

    # 2 & 3. User selects a game -> Backend returns available rooms
    path('user/games/<str:game_id_or_slug>/rooms/', UserAvailableRoomsView.as_view(), name='user-game-rooms'),

    # 4. User selects a room
    path('user/rooms/<str:room_id_or_code>/', UserGameRoomDetailView.as_view(), name='user-room-detail'),

    # 5-9. User enters coins & joins room (balance check, capacity check, coins locked)
    path('user/rooms/<str:room_id_or_code>/join/', UserJoinGameRoomView.as_view(), name='user-room-join'),

    # 10 & 11. User leaves before game starts (locked coins released)
    path('user/rooms/<str:room_id_or_code>/leave/', UserLeaveGameRoomView.as_view(), name='user-room-leave'),

    # 12. Game starts -> participation becomes active
    path('user/rooms/<str:room_id_or_code>/start/', UserStartGameRoomView.as_view(), name='user-room-start'),

    # User room participation history & active table status
    path('user/history/', UserRoomHistoryView.as_view(), name='user-room-history'),
    path('user/active/', UserCurrentActiveRoomView.as_view(), name='user-room-active'),

    # ========================================================================
    # Admin Room Management Endpoints (Strictly Restricted to IsAdminRole)
    # ========================================================================
    path('admin/', AdminGameRoomListCreateView.as_view(), name='admin-room-list-create'),
    path('admin/matches/', AdminMatchRoomListCreateView.as_view(), name='admin-match-room-list-create'),
    path('admin/matches/<str:room_id>/simulate-join/', AdminMatchRoomActionView.as_view(), {'action': 'simulate-join'}, name='admin-match-room-simulate-join'),
    path('admin/matches/<str:room_id>/reset-joined/', AdminMatchRoomActionView.as_view(), {'action': 'reset-joined'}, name='admin-match-room-reset-joined'),
    path('admin/matches/<str:room_id>/', AdminMatchRoomActionView.as_view(), name='admin-match-room-detail-action'),
    path('admin/<str:room_id_or_code>/', AdminGameRoomDetailView.as_view(), name='admin-room-detail'),
    path('admin/<str:room_id_or_code>/toggle-status/', AdminGameRoomToggleStatusView.as_view(), name='admin-room-toggle-status'),
    path('admin/<str:room_id_or_code>/players/', AdminGameRoomPlayersView.as_view(), name='admin-room-players'),
    path('admin/<str:room_id_or_code>/players/<int:player_id>/remove/', AdminGameRoomPlayerRemoveView.as_view(), name='admin-room-player-remove'),

    # ========================================================================
    # Public Hero Section Banners
    # ========================================================================
    path('hero-banners/', PublicHeroBannersView.as_view(), name='public-hero-banners'),
    path('hero/', PublicHeroBannersView.as_view(), name='public-hero-banners-alias'),
    path('scheduled/', PublicScheduledRoomListView.as_view(), name='public-scheduled-rooms'),
    path('scheduled/<str:room_id>/open/', PublicScheduledRoomOpenCheckView.as_view(), name='public-scheduled-room-open'),

    # ========================================================================
    # Admin CMS Banners Management Endpoints
    # ========================================================================
    path('admin/banners/', AdminBannerListCreateView.as_view(), name='admin-banners-list-create'),
    path('admin/banners/<str:slot_id>/', AdminBannerDetailView.as_view(), name='admin-banners-detail'),

    # ========================================================================
    # Public Platform GameRoom Tables
    # ========================================================================
    path('tables/', PublicGameRoomListView.as_view(), name='public-table-list'),
    path('tables/<str:room_id_or_code>/', PublicGameRoomDetailView.as_view(), name='public-table-detail'),

    # ========================================================================
    # Ephemeral / Player Custom Rooms
    # ========================================================================
    path('', RoomListCreateView.as_view(), name='room-list-create'),
    path('create/', RoomListCreateView.as_view(), name='room-create-alias'),
    path('<str:room_id_or_code>/', RoomDetailView.as_view(), name='room-detail'),
    path('<str:room_id_or_code>/join/', RoomJoinView.as_view(), name='room-join'),
    path('<str:room_id_or_code>/leave/', RoomLeaveView.as_view(), name='room-leave'),
    path('<str:room_id_or_code>/cancel/', RoomCancelView.as_view(), name='room-cancel'),
    path('<str:room_id_or_code>/ready/', RoomReadyToggleView.as_view(), name='room-ready-toggle'),
    path('<str:room_id_or_code>/start/', RoomStartView.as_view(), name='room-start'),
]
