"""
User Domain Business Logic Service.
Handles player registration by agents, profile updates, and credentials workflows.
"""
from django.db import transaction
from core.exceptions import ValidationException, EntityNotFoundException, PermissionDeniedException
from apps.users.repositories import UserRepository


class UserService:
    """Service handling player account operations."""

    @classmethod
    @transaction.atomic
    def register_player_by_agent(cls, agent_user, validated_data: dict) -> tuple:
        """
        Agent creates a downline player account.
        Generates temporary credentials and provisions player wallet.
        """
        phone = validated_data.get('phone', '').strip()
        username = validated_data.get('username', '').strip() or f"user_{phone[-6:]}"
        name = validated_data.get('name', '').strip()
        password = validated_data.get('password')

        if UserRepository.get_by_phone(phone):
            raise ValidationException(message="A user with this mobile number already exists.")

        if UserRepository.get_by_username(username):
            raise ValidationException(message="A user with this username already exists.")

        user = UserRepository.create_player(
            username=username,
            phone=phone,
            password=password,
            name=name,
            agent=agent_user
        )

        from apps.wallets.services import WalletService
        wallet = WalletService.get_or_create_wallet(user)

        return user, wallet

    @classmethod
    def change_password(cls, user, old_password: str, new_password: str) -> None:
        """Validates current password and updates to new password, clearing must_change_password flag."""
        if not user.check_password(old_password):
            raise ValidationException(message="Current password is incorrect.")
        if old_password == new_password:
            raise ValidationException(message="New password must be different from current password.")

        user.set_password(new_password)
        user.must_change_password = False
        user.is_first_login = False
        user.save(update_fields=['password', 'must_change_password', 'is_first_login', 'updated_at'])

