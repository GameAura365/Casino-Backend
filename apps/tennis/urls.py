"""URL routes for Live Tennis Data."""
from django.urls import path

from .views import (
    AdminTennisMatchesView,
    TennisMatchDetailView,
    TennisMatchesView,
)

app_name = 'tennis'

urlpatterns = [
    path('matches/', TennisMatchesView.as_view(), name='tennis-matches'),
    path('matches/<str:match_id>/', TennisMatchDetailView.as_view(), name='tennis-match-detail'),
    path('admin/matches/', AdminTennisMatchesView.as_view(), name='tennis-admin-matches'),
]

