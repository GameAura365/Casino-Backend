from django.urls import path
from .views import (
    ActiveGameSessionListView,
    CancelGameSessionView,
    CompleteGameSessionView,
    CreateGameSessionView,
    DisconnectPlayerView,
    EngineSettleGameSessionView,
    GameSessionDetailView,
    ReconnectPlayerView,
    RoomSessionHistoryView,
    SettlementAuditView,
    UserGameHistoryView,
)

app_name = 'game_sessions'

urlpatterns = [
    # 1. Create game sessions when rooms are ready
    path('create/', CreateGameSessionView.as_view(), name='session-create'),

    # 5. Track ongoing sessions
    path('active/', ActiveGameSessionListView.as_view(), name='active-sessions'),

    # 8. Maintain game participation history for user
    path('history/', UserGameHistoryView.as_view(), name='user-session-history'),

    # 10. Multi-session room history over time
    path('room/<str:room_code_or_id>/history/', RoomSessionHistoryView.as_view(), name='room-session-history'),

    # 4 & 5. Session details & status inspection
    path('<str:session_code_or_id>/', GameSessionDetailView.as_view(), name='session-detail'),

    # 6. Handle player disconnections & reconnections
    path('<str:session_code_or_id>/disconnect/', DisconnectPlayerView.as_view(), name='session-disconnect'),
    path('<str:session_code_or_id>/reconnect/', ReconnectPlayerView.as_view(), name='session-reconnect'),

    # 7. Handle game cancellations (refunds all participants)
    path('<str:session_code_or_id>/cancel/', CancelGameSessionView.as_view(), name='session-cancel'),

    # 9. Validate game completion (settles pot & creates GameResult)
    path('<str:session_code_or_id>/complete/', CompleteGameSessionView.as_view(), name='session-complete'),

    # Settlement System - Trusted backend engine settlement & audit ledger
    path('<str:session_code_or_id>/settle/', EngineSettleGameSessionView.as_view(), name='session-settle'),
    path('<str:session_code_or_id>/settlement/', SettlementAuditView.as_view(), name='session-settlement-audit'),
]
