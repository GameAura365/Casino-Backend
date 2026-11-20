"""
Serializers for Game Session Management domain.
"""
from decimal import Decimal
from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import GameParticipant, GameResult, GameSession

User = get_user_model()


class ParticipantUserSummarySerializer(serializers.ModelSerializer):
    """Compact user profile for participant responses."""
    class Meta:
        model = User
        fields = ('id', 'username', 'email', 'role')


class GameParticipantSerializer(serializers.ModelSerializer):
    """Detailed participant serializer."""
    user = ParticipantUserSummarySerializer(read_only=True)
    display_name = serializers.ReadOnlyField()
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = GameParticipant
        fields = (
            'id',
            'user',
            'seat_number',
            'is_bot',
            'bot_name',
            'display_name',
            'entry_coins',
            'status',
            'status_display',
            'disconnected_at',
            'reconnected_at',
            'disconnection_reason',
            'is_winner',
            'rank',
            'coins_won',
            'joined_at',
            'left_at',
        )
        read_only_fields = fields


# Backward-compatible alias
SessionParticipantSerializer = GameParticipantSerializer


class GameResultSerializer(serializers.ModelSerializer):
    """Detailed result serializer."""
    winner = ParticipantUserSummarySerializer(read_only=True)
    winner_username = serializers.ReadOnlyField(source='winner.username')

    class Meta:
        model = GameResult
        fields = (
            'id',
            'winner',
            'winner_username',
            'winning_amount',
            'platform_fee_collected',
            'net_payout',
            'is_validated',
            'validation_hash',
            'settlement_status',
            'settlement_reference',
            'is_settled',
            'settled_at',
            'is_tie',
            'payout_breakdown',
            'result_summary',
            'completed_at',
        )
        read_only_fields = fields


class GameSessionSerializer(serializers.ModelSerializer):
    """Summary view for session lists."""
    participants = GameParticipantSerializer(many=True, read_only=True)
    room_display_name = serializers.ReadOnlyField()
    game_title = serializers.ReadOnlyField()
    participant_count = serializers.ReadOnlyField()
    active_participant_count = serializers.ReadOnlyField()
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = GameSession
        fields = (
            'id',
            'session_code',
            'session_number',
            'room_display_name',
            'game_title',
            'status',
            'status_display',
            'is_settled',
            'settled_at',
            'total_pot',
            'platform_fee_percent',
            'participant_count',
            'active_participant_count',
            'started_at',
            'ended_at',
            'cancellation_reason',
            'participants',
            'created_at',
        )
        read_only_fields = fields


class GameSessionDetailSerializer(serializers.ModelSerializer):
    """Full detail view of a session including participants and result."""
    participants = GameParticipantSerializer(many=True, read_only=True)
    result = GameResultSerializer(read_only=True)
    room_display_name = serializers.ReadOnlyField()
    game_title = serializers.ReadOnlyField()
    participant_count = serializers.ReadOnlyField()
    active_participant_count = serializers.ReadOnlyField()
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = GameSession
        fields = (
            'id',
            'session_code',
            'session_number',
            'room_display_name',
            'game_title',
            'status',
            'status_display',
            'is_settled',
            'settled_at',
            'total_pot',
            'platform_fee_percent',
            'participant_count',
            'active_participant_count',
            'started_at',
            'ended_at',
            'cancellation_reason',
            'participants',
            'result',
            'created_at',
            'updated_at',
        )
        read_only_fields = fields


class CreateGameSessionSerializer(serializers.Serializer):
    """Input validation for creating a session for a room."""
    room = serializers.CharField(
        max_length=50,
        help_text="Room ID or Room Code of the ready GameRoom"
    )


class DisconnectPlayerSerializer(serializers.Serializer):
    """Input validation for player disconnection."""
    user_id = serializers.IntegerField(
        required=False,
        help_text="ID of the user who disconnected (defaults to requesting user if not provided)"
    )
    reason = serializers.CharField(
        required=False,
        default="Connection lost",
        allow_blank=True,
        help_text="Reason for disconnection"
    )


class ReconnectPlayerSerializer(serializers.Serializer):
    """Input validation for player reconnection."""
    user_id = serializers.IntegerField(
        required=False,
        help_text="ID of the user who reconnected (defaults to requesting user)"
    )


class CompleteGameSessionSerializer(serializers.Serializer):
    """Input validation for completing a session and validating results."""
    winner_id = serializers.IntegerField(
        help_text="User ID of the winning player"
    )
    result_summary = serializers.DictField(
        required=False,
        default=dict,
        help_text="Optional structured metadata describing match outcome"
    )


class EngineSettleGameSessionSerializer(serializers.Serializer):
    """
    Input validation for trusted backend engine settlement endpoint.
    Explicitly ignores client-reported coin amounts to prevent injection attacks.
    """
    OUTCOME_CHOICES = (
        ('WIN', 'Single Winner'),
        ('TIE', 'Tie / Split Pot'),
        ('CANCELLED', 'Cancelled / Full Refund'),
        ('REFUND', 'Administrative Refund'),
    )

    outcome_type = serializers.ChoiceField(
        choices=OUTCOME_CHOICES,
        default='WIN',
        help_text="Match outcome type: WIN, TIE, or CANCELLED/REFUND"
    )
    winner_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="User ID of the single winner (required for WIN)"
    )
    tie_winner_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        default=list,
        help_text="List of User IDs who tied (required for TIE)"
    )
    engine_signature = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="Cryptographic signature from trusted game engine"
    )
    settlement_reference = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="External or idempotency settlement reference key"
    )
    round_data = serializers.DictField(
        required=False,
        default=dict,
        help_text="Match scoreboards, round statistics, and engine metadata"
    )
    client_reported_pot = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        required=False,
        help_text="Simulated frontend client amount (strictly ignored by backend settlement math)"
    )

    def validate(self, attrs):
        outcome_type = attrs.get('outcome_type', 'WIN')
        if outcome_type == 'WIN' and not attrs.get('winner_id'):
            raise serializers.ValidationError({"winner_id": "winner_id is required when outcome_type is 'WIN'."})
        if outcome_type == 'TIE':
            ties = attrs.get('tie_winner_ids', [])
            if not ties or len(ties) < 2:
                raise serializers.ValidationError({"tie_winner_ids": "At least 2 winner IDs are required for a tie."})
        return attrs


class CancelGameSessionSerializer(serializers.Serializer):
    """Input validation for cancelling a session."""
    reason = serializers.CharField(
        required=False,
        default="Session cancelled by admin/system",
        allow_blank=True,
        help_text="Reason for session cancellation"
    )


class UserGameHistorySerializer(serializers.ModelSerializer):
    """Representation of historical game session participation for players."""
    session_code = serializers.ReadOnlyField(source='session.session_code')
    session_number = serializers.ReadOnlyField(source='session.session_number')
    session_status = serializers.ReadOnlyField(source='session.status')
    room_name = serializers.ReadOnlyField(source='session.room_display_name')
    game_title = serializers.ReadOnlyField(source='session.game_title')
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = GameParticipant
        fields = (
            'id',
            'session_id',
            'session_code',
            'session_number',
            'session_status',
            'room_name',
            'game_title',
            'seat_number',
            'entry_coins',
            'status',
            'status_display',
            'is_winner',
            'rank',
            'coins_won',
            'joined_at',
            'left_at',
        )
        read_only_fields = fields
