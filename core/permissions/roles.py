"""
Role-based Authorization Permissions.
"""
from rest_framework.permissions import BasePermission
from core.constants.roles import UserRole


class IsAdminRole(BasePermission):
    """Allows access only to authenticated users with ADMIN role."""
    message = "Access denied: Administrator privileges required."

    def has_permission(self, request, view):
        return bool(
            request.user and
            request.user.is_authenticated and
            (getattr(request.user, 'role', None) == UserRole.ADMIN or request.user.is_staff or request.user.is_superuser)
        )


class IsAgentRole(BasePermission):
    """Allows access only to authenticated users with AGENT role (or admin)."""
    message = "Access denied: Agent privileges required."

    def has_permission(self, request, view):
        return bool(
            request.user and
            request.user.is_authenticated and
            (getattr(request.user, 'role', None) in (UserRole.AGENT, UserRole.ADMIN) or request.user.is_staff)
        )


class IsUserRole(BasePermission):
    """Allows access only to authenticated players with USER role."""
    message = "Access denied: Player privileges required."

    def has_permission(self, request, view):
        return bool(
            request.user and
            request.user.is_authenticated and
            getattr(request.user, 'role', None) == UserRole.USER
        )


class IsAgentOrAdmin(BasePermission):
    """Allows access to either an Agent or an Administrator."""
    message = "Access denied: Operator or Admin privileges required."

    def has_permission(self, request, view):
        return bool(
            request.user and
            request.user.is_authenticated and
            (getattr(request.user, 'role', None) in (UserRole.AGENT, UserRole.ADMIN) or request.user.is_staff)
        )

