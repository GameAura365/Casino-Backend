"""Serializers for Sportradar Sports Events and Streaming Session responses."""
from rest_framework import serializers

from apps.sports.models import SportsEvent, StreamingSession


class SportsEventSerializer(serializers.ModelSerializer):
    eventId = serializers.CharField(source='external_event_id')
    homeTeam = serializers.CharField(source='home_team')
    awayTeam = serializers.CharField(source='away_team')
    startTime = serializers.DateTimeField(source='start_time', allow_null=True)
    name = serializers.SerializerMethodField()

    class Meta:
        model = SportsEvent
        fields = [
            'id',
            'eventId',
            'name',
            'sport',
            'tournament',
            'homeTeam',
            'awayTeam',
            'startTime',
            'status',
        ]

    @staticmethod
    def get_name(obj: SportsEvent) -> str:
        return obj.name


class StreamingSessionSerializer(serializers.ModelSerializer):
    eventId = serializers.CharField(source='event.external_event_id', read_only=True)
    streamStatus = serializers.CharField(source='stream_status')
    streamType = serializers.CharField(source='stream_type')
    expiresAt = serializers.DateTimeField(source='expires_at', allow_null=True)
    createdAt = serializers.DateTimeField(source='created_at')

    class Meta:
        model = StreamingSession
        fields = [
            'id',
            'eventId',
            'streamStatus',
            'streamType',
            'expiresAt',
            'createdAt',
        ]

