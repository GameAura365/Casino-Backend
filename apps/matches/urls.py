"""
Matches Domain URL Routing.
"""
from django.urls import path
from .views import (
    PublicRoomListView,
    PublicRoomDetailView,
    AdminMatchRoomListCreateView,
    AdminMatchRoomActionView,
)

app_name = 'matches'

urlpatterns = [
    path('rooms/', PublicRoomListView.as_view(), name='room-list'),
    path('rooms/<str:room_id_or_code>/', PublicRoomDetailView.as_view(), name='room-detail'),
    path('admin/rooms/', AdminMatchRoomListCreateView.as_view(), name='admin-room-list'),
    path('admin/rooms/<str:room_id>/simulate-join/', AdminMatchRoomActionView.as_view(), {'action': 'simulate-join'}, name='admin-room-simulate-join'),
    path('admin/rooms/<str:room_id>/reset-joined/', AdminMatchRoomActionView.as_view(), {'action': 'reset-joined'}, name='admin-room-reset-joined'),
    path('admin/rooms/<str:room_id>/', AdminMatchRoomActionView.as_view(), name='admin-room-action'),
]

