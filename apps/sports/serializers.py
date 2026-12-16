"""Serializers for Sports Events and Live Streaming Session responses."""
from rest_framework import serializers

from apps.sports.models import SportsBet, SportsEvent, StreamingSession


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


class SportsBetSerializer(serializers.ModelSerializer):
    eventId = serializers.CharField(source='event_id')
    eventName = serializers.CharField(source='event_name')
    competitionName = serializers.CharField(source='competition_name')
    marketId = serializers.CharField(source='market_id')
    marketName = serializers.CharField(source='market_name')
    marketType = serializers.CharField(source='market_type')
    selectionId = serializers.CharField(source='selection_id')
    runnerName = serializers.CharField(source='runner_name')
    betSide = serializers.CharField(source='bet_side')
    odds = serializers.FloatField()
    lineValue = serializers.FloatField(source='line_value', allow_null=True)
    stake = serializers.FloatField()
    riskAmount = serializers.FloatField(source='risk_amount')
    potentialProfit = serializers.FloatField(source='potential_profit')
    payoutAmount = serializers.FloatField(source='payout_amount')
    winnerSelectionId = serializers.CharField(source='winner_selection_id')
    resultSummary = serializers.CharField(source='result_summary')
    placedAt = serializers.DateTimeField(source='placed_at')
    settledAt = serializers.DateTimeField(source='settled_at', allow_null=True)

    class Meta:
        model = SportsBet
        fields = [
            'id',
            'sport',
            'eventId',
            'eventName',
            'competitionName',
            'marketId',
            'marketName',
            'marketType',
            'selectionId',
            'runnerName',
            'betSide',
            'odds',
            'lineValue',
            'stake',
            'riskAmount',
            'potentialProfit',
            'payoutAmount',
            'status',
            'winnerSelectionId',
            'resultSummary',
            'placedAt',
            'settledAt',
        ]

