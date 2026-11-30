"""
Authentication & Token Orchestration Service.
"""
from django.contrib.auth import authenticate
from core.exceptions import ValidationException, EntityNotFoundException
from core.authentication import get_tokens_for_user
from apps.users.repositories import UserRepository


class AuthService:
    """Handles login, token lifecycle, and session recovery."""

    @classmethod
    def authenticate_credentials(cls, username_or_phone: str, password: str, required_role: str = None) -> tuple:
        """Authenticates user via username or phone."""
        identifier = str(username_or_phone).strip()
        user = UserRepository.get_by_username(identifier) or UserRepository.get_by_phone(identifier)

        if not user or not user.check_password(password):
            raise ValidationException(message="Invalid credentials. Please verify your username and password.")

        if not user.is_active:
            raise ValidationException(message="Your account has been deactivated. Please contact support.")

        if required_role and user.role != required_role:
            raise ValidationException(message=f"Access denied: Not authorized for {required_role} portal.")

        tokens = get_tokens_for_user(user)
        return user, tokens

    @classmethod
    def generate_seamless_token(cls, username_or_id: str, expected_role: str = None) -> tuple:
        """Generates fresh JWT tokens for an active, authorized user/agent session."""
        identifier = str(username_or_id).strip()
        user = UserRepository.get_by_username(identifier)
        if not user and identifier.isdigit():
            user = UserRepository.get_by_id(int(identifier))

        if not user:
            raise EntityNotFoundException(message=f"Account '{identifier}' does not exist.")

        if not user.is_active:
            raise ValidationException(message="Your account has been deactivated. Please contact support.")

        if expected_role and user.role != expected_role:
            raise ValidationException(message=f"Access denied: Not authorized for {expected_role} portal.")

        if getattr(user, 'must_change_password', False):
            raise ValidationException(message="Password change required before a token can be issued.")

        tokens = get_tokens_for_user(user)
        return user, tokens

