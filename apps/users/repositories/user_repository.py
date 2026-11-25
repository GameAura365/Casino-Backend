"""
User Database Access Repository.
Encapsulates all database queries and transactions for User entities.
"""
from typing import Optional
from django.db.models import Q, QuerySet
from apps.users.models import User, UserProfile
from core.exceptions import EntityNotFoundException


class UserRepository:
    """Repository for player and generic user queries."""

    @classmethod
    def get_by_id(cls, user_id: int) -> Optional[User]:
        return User.objects.filter(id=user_id).first()

    @classmethod
    def get_by_username(cls, username: str) -> Optional[User]:
        return User.objects.filter(username__iexact=str(username).strip()).first()

    @classmethod
    def get_by_phone(cls, phone: str) -> Optional[User]:
        return User.objects.filter(phone=str(phone).strip()).first()

    @classmethod
    def get_active_players(cls) -> QuerySet[User]:
        return User.objects.filter(role=User.Role.USER).select_related('user_profile', 'user_profile__agent').order_by('-date_joined')

    @classmethod
    def get_users_by_agent(cls, agent_user) -> QuerySet[User]:
        return User.objects.filter(
            role=User.Role.USER,
            user_profile__agent=agent_user
        ).select_related('user_profile').order_by('-date_joined')

    @classmethod
    def filter_players(cls, search: str = None, is_active: bool = None) -> QuerySet[User]:
        qs = User.objects.filter(role=User.Role.USER).select_related('user_profile', 'user_profile__agent')
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        if search:
            s = search.strip()
            qs = qs.filter(
                Q(username__icontains=s) |
                Q(phone__icontains=s) |
                Q(name__icontains=s)
            )
        return qs.order_by('-date_joined')

    @classmethod
    def create_player(cls, username: str, phone: str, password: str, name: str = "", email: str = None, agent=None, is_active: bool = True) -> User:
        user_email = email or f"{username}@gameplatform.local"
        user = User.objects.create_user(
            username=username,
            email=user_email,
            phone=phone,
            password=password,
            name=name,
            role=User.Role.USER,
            is_active=is_active,
            must_change_password=True,
            is_first_login=True
        )
        UserProfile.objects.create(user=user, agent=agent)
        return user

    @classmethod
    def update_user(cls, user: User, **kwargs) -> User:
        for k, v in kwargs.items():
            if hasattr(user, k):
                setattr(user, k, v)
        user.save(update_fields=list(kwargs.keys()) + ['updated_at'])
        return user

    @classmethod
    def toggle_status(cls, user: User) -> bool:
        user.is_active = not user.is_active
        user.save(update_fields=['is_active', 'updated_at'])
        return user.is_active

    @classmethod
    def toggle_active_status(cls, user_id: int) -> User:
        user = cls.get_by_id(user_id)
        if not user:
            raise EntityNotFoundException(message=f"User #{user_id} not found.")
        user.is_active = not user.is_active
        user.save(update_fields=['is_active', 'updated_at'])
        return user
