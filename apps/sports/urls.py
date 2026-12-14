"""URL routes for Live Sports Events & Sportradar AV Stream endpoints."""
from django.urls import path

from .views import (
    SportsEventDetailView,
    SportsEventListView,
    SportsEventStreamView,
)

app_name = 'sports'

urlpatterns = [
    path('events/', SportsEventListView.as_view(), name='sports-events-list'),
    path('events/<str:event_id>/', SportsEventDetailView.as_view(), name='sports-event-detail'),
    path('events/<str:event_id>/stream/', SportsEventStreamView.as_view(), name='sports-event-stream'),
]

