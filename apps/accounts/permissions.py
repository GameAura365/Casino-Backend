"""
Role-based and object-level permission classes for Django REST Framework.
"""
from rest_framework.permissions import BasePermission, IsAuthenticated


class IsAdminRole(BasePermission):
    """
    Allows access only to authenticated users with ADMIN role or superuser status.
    """
    message = "Access restricted to Platform Administrators."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_admin_role
        )


class IsAdminOrManagerRole(BasePermission):
    """
    Allows access to Platform Administrators (ADMIN) or Casino Managers (MANAGER).
    """
    message = "Access restricted to Administrators or Casino Managers."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and (request.user.is_admin_role or request.user.is_manager_role)
        )


class IsAgentRole(BasePermission):
    """
    Allows access only to authenticated users with AGENT role who have completed initial password change.
    """
    message = "Access restricted to Platform Agents."

    def has_permission(self, request, view):
        if not bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_agent_role
        ):
            return False
        if getattr(request.user, 'must_change_password', False):
            self.message = "Password change required. You must change your password before accessing protected agent APIs."
            return False
        return True


class IsUserRole(BasePermission):
    """
    Allows access only to regular players/users (USER role).
    """
    message = "Access restricted to registered Players/Users."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_user_role
        )


class IsAgentOrAdmin(BasePermission):
    """
    Allows access to either Agents or Administrators.
    """
    message = "Access restricted to Agents and Administrators."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and (request.user.is_agent_role or request.user.is_admin_role)
        )


class CanAgentManageUser(BasePermission):
    """
    Permission allowing an Agent to change password/manage ONLY users registered
    under their agency, or allowing an Admin to manage any user.
    """
    message = "You can only manage users registered under your agency."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and (request.user.is_agent_role or request.user.is_admin_role)
        )

    def has_object_permission(self, request, view, obj):
        # Admin can manage any user
        if request.user.is_admin_role:
            return True

        # Target user must have role USER
        if obj.role != obj.Role.USER:
            return False

        # Agent can only manage users assigned to them
        if hasattr(obj, 'user_profile') and obj.user_profile.agent == request.user:
            return True

        return False


class CanAdminManageAgent(BasePermission):
    """
    Permission allowing only Administrators to change password or manage Agents.
    """
    message = "Access restricted. Only Administrators can manage Agent credentials."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_admin_role
        )

    def has_object_permission(self, request, view, obj):
        return bool(request.user.is_admin_role and obj.role == obj.Role.AGENT)


class IsOwnerOnly(BasePermission):
    """
    Strict object-level permission: user can only access their own profile.
    """
    message = "You cannot access or modify another user's profile."

    def has_object_permission(self, request, view, obj):
        if not request.user or not request.user.is_authenticated:
            return False
        if hasattr(obj, 'user'):
            return obj.user == request.user
        return obj == request.user


# Convenient aliases matching prompt specifications
IsAgent = IsAgentRole
IsEndUser = IsUserRole


class MustChangePasswordGate(BasePermission):
    """
    Custom Security Gate:
    If a user account has `must_change_password = True` (e.g. temporary credentials
    assigned by agent), blocks access to ALL protected user APIs except the
    password change endpoint.
    """
    message = "Password change required. You must change your temporary password before accessing any platform services."

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return True

        if getattr(request.user, 'must_change_password', False):
            # Match explicit view classes rather than substrings of the URL
            # path; substring checks (``'logout' in path``) can be bypassed by
            # any route that happens to contain the word.
            allowed_view_names = {
                'UserChangePasswordView',
                'UserAuthChangePasswordView',
                'AgentAuthChangePasswordView',
                'AdminChangePasswordView',
                'AgentUserChangePasswordView',
                'AgentChangeUserPasswordView',
                'AdminChangeAgentPasswordView',
                'LogoutView',
                'UserLogoutView',
                'AgentAuthLogoutView',
                'TokenRefreshView',
                'CustomTokenRefreshView',
                'TokenVerifyView',
            }
            if view.__class__.__name__ not in allowed_view_names:
                return False
        return True

