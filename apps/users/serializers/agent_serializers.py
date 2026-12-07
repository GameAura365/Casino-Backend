"""
Agent Domain Serializers.
"""
from rest_framework import serializers
from apps.users.models import User, AgentProfile, AgentCoinRequest


class AgentProfileSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)
    name = serializers.CharField(source='user.name', read_only=True)
    phone = serializers.CharField(source='user.phone', read_only=True)
    commission_rate = serializers.DecimalField(
        source='commission_percentage', max_digits=5, decimal_places=2, read_only=True
    )

    class Meta:
        model = AgentProfile
        fields = ('id', 'agent_code', 'username', 'name', 'phone', 'commission_rate', 'status', 'created_at')


class AgentCoinRequestSerializer(serializers.ModelSerializer):
    agent_username = serializers.CharField(source='agent.username', read_only=True)
    admin_notes = serializers.CharField(source='admin_remarks', read_only=True)

    class Meta:
        model = AgentCoinRequest
        fields = ('id', 'request_id', 'agent_username', 'amount', 'status', 'created_at', 'admin_notes')

