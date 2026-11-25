"""
Security Gates and Checkpoints.
"""
from rest_framework.permissions import BasePermission
from rest_framework.exceptions import PermissionDenied


class MustChangePasswordGate(BasePermission):
    """
    Enforces password change for users flagged with must_change_password=True.
    Whitelists only password change and logout endpoints.
    """
    EXEMPT_PATHS = (
        '/api/accounts/change-password/',
        '/api/agent/change-password/',
        '/api/user/change-password/',
        '/api/accounts/logout/',
        '/api/agent/logout/',
        '/api/v1/users/change-password/',
        '/api/v1/users/logout/',
    )

    def has_permission(self, request, view):
        user = getattr(request, 'user', None)
        if not user or not user.is_authenticated:
            return True

        if getattr(user, 'must_change_password', False):
            path = request.path
            if any(path.rstrip('/').endswith(ep.rstrip('/')) for ep in self.EXEMPT_PATHS):
                return True
            raise PermissionDenied(
                detail="Password change required: You must change your temporary password before accessing other features.",
                code="must_change_password"
            )

        return True

