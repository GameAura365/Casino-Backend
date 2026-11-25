"""
JWT Authentication Helpers.
"""
from rest_framework_simplejwt.tokens import RefreshToken


def get_tokens_for_user(user) -> dict:
    """Generates standard access and refresh JWT pair with embedded claims."""
    refresh = RefreshToken.for_user(user)
    refresh['role'] = getattr(user, 'role', 'USER')
    refresh['username'] = user.username
    refresh['name'] = getattr(user, 'name', '') or user.username
    refresh['is_first_login'] = getattr(user, 'is_first_login', False)
    refresh['must_change_password'] = getattr(user, 'must_change_password', False)

    return {
        'refresh': str(refresh),
        'access': str(refresh.access_token),
    }

