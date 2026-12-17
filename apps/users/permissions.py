"""Role-based authorization: initial permission matrix and the DRF permission that applies it.

- 401 (NotAuthenticated / AuthenticationFailed): no token; an invalid or expired one; or an
  account without an active platform user. Raised by the authentication layer,
  ``IsAuthenticated`` and ``HasRolePermission``.
- 403 (PermissionDenied): the platform user is active, but its role cannot perform that
  operation on that resource.

This check uses the S3-03 matrix until S4-06 switches to stored grants.
A role without a matrix entry is denied everything.
"""

from django.core.exceptions import ImproperlyConfigured
from rest_framework.exceptions import NotAuthenticated
from rest_framework.permissions import BasePermission

from .authentication import get_profile
from .models import User


class Operation:
    VIEW = "view"
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    CREATE_INLINE = "create_inline"


ALL_OPERATIONS = frozenset({Operation.VIEW, Operation.CREATE, Operation.UPDATE, Operation.DELETE})

# HTTP method -> operation checked in the matrix. Methods not listed are denied.
METHOD_OPERATIONS = {
    "GET": Operation.VIEW,
    "HEAD": Operation.VIEW,
    "OPTIONS": Operation.VIEW,
    "POST": Operation.CREATE,
    "PUT": Operation.UPDATE,
    "PATCH": Operation.UPDATE,
    "DELETE": Operation.DELETE,
}


class Resource:
    CATALOGS = "catalogs"
    DATASETS = "datasets"
    DATASET_VERSIONS = "dataset_versions"
    USERS = "users"


# Initial permission matrix: role -> resource -> allowed operations.
# Only the administrator role exists for now (PO decision), with full access.
PERMISSION_MATRIX = {
    User.UserRole.ADMINISTRATOR: {
        Resource.CATALOGS: frozenset({Operation.VIEW, Operation.CREATE_INLINE}),
        Resource.DATASETS: ALL_OPERATIONS,
        Resource.DATASET_VERSIONS: ALL_OPERATIONS,
        Resource.USERS: ALL_OPERATIONS,
    },
}

DEFAULT_DENIED_MESSAGE = "No tienes permiso para realizar esta acción."
INACTIVE_PROFILE_MESSAGE = "La solicitud requiere un perfil de plataforma activo."
ADMINISTRATOR_ONLY_MESSAGE = "Solo el administrador puede realizar esta acción."


def require_active_profile(account):
    """Return the active platform user of ``account`` or raise 401."""
    profile = get_profile(account)
    if profile is None or not profile.is_active:
        raise NotAuthenticated(INACTIVE_PROFILE_MESSAGE)
    return profile


def role_can(role, resource, operation):
    """Return True when the matrix allows ``role`` to perform ``operation`` on ``resource``."""
    return operation in PERMISSION_MATRIX.get(role, {}).get(resource, frozenset())


class HasRolePermission(BasePermission):
    """Allow the request only if the user's role may perform the operation on the view's resource.

    Views declare the resource they expose with ``permission_resource``, may map an HTTP
    method to a specific operation with ``permission_operations`` (for example
    ``{"POST": "create_inline"}``) and may give their own 403 message per operation with
    ``permission_denied_messages``.
    Put this class after ``IsAuthenticated`` so anonymous requests get 401.
    """

    message = DEFAULT_DENIED_MESSAGE

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False

        resource = getattr(view, "permission_resource", None)
        if resource is None:
            view_name = type(view).__name__
            raise ImproperlyConfigured(
                f"{view_name} uses HasRolePermission but does not define permission_resource."
            )

        # Also enforced by PlatformJWTAuthentication; checked again here so other
        # authentication paths (sessions, force_authenticate) cannot skip it.
        profile = require_active_profile(request.user)

        operations = getattr(view, "permission_operations", {})
        operation = operations.get(request.method, METHOD_OPERATIONS.get(request.method))
        messages = getattr(view, "permission_denied_messages", {})
        self.message = messages.get(operation, DEFAULT_DENIED_MESSAGE)
        if operation is None:
            return False

        return role_can(profile.role_id, resource, operation)


class IsAdministrator(BasePermission):
    """Allow the request only to the administrator (a Django superuser with an active profile).

    Protects the resources that are exclusive to the administrator, such as
    Configuration. Put this class after ``IsAuthenticated`` so anonymous requests get 401.
    """

    message = ADMINISTRATOR_ONLY_MESSAGE

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        require_active_profile(request.user)
        return bool(request.user.is_superuser)
