"""
User Domain Serializers.
"""
from rest_framework import serializers
from apps.users.models import User, UserProfile


class UserListSerializer(serializers.ModelSerializer):
    agent_username = serializers.CharField(source='user_profile.agent.username', read_only=True, default='')

    class Meta:
        model = User
        fields = ('id', 'username', 'name', 'phone', 'email', 'role', 'is_active', 'date_joined', 'agent_username')


class UserProfileSerializer(serializers.ModelSerializer):
    agent_code = serializers.CharField(source='user_profile.agent.agent_profile.agent_code', read_only=True, default='')
    agent_name = serializers.CharField(source='user_profile.agent.name', read_only=True, default='')

    class Meta:
        model = User
        fields = ('id', 'username', 'name', 'phone', 'email', 'role', 'is_active', 'date_joined', 'agent_code', 'agent_name')

