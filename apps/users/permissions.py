"""Effective authorization (S4-06): stored role grants checked on every request.

Flow (05 - Flujos de Autenticación, section 6):

1. 401 (NotAuthenticated / AuthenticationFailed): no token; an invalid or expired one; or an
   account without an active platform user. Raised by the authentication layer,
   ``IsAuthenticated`` and the permission classes below.
2. The superuser (``account.is_superuser``) may do everything.
3. Resources exclusive to the administrator (users, roles, configuration) return 403 to
   every other profile (``IsAdministrator``).
4. Any other operation needs an active role that grants ``resource.operation``
   (``HasRolePermission``); otherwise 403.

Grants are read from the database on each request, so a change to a role, its
permissions or the profile's role applies to the next request with the same token.
"""

from django.core.exceptions import ImproperlyConfigured
from rest_framework.exceptions import NotAuthenticated
from rest_framework.permissions import BasePermission

from .authentication import get_profile
from .models import Permission


class Operation:
    VIEW = "view"
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    CREATE_INLINE = "create_inline"
    INGEST = "ingest"


# HTTP method -> operation checked against the role grants. Methods not listed are denied.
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
    DASHBOARD = "dashboard"
    DATASETS = "datasets"
    DATASET_VERSIONS = "dataset_versions"
    MODELS = "models"
    MODEL_VERSIONS = "model_versions"
    METRIC_DEFINITIONS = "metric_definitions"
    EXPERIMENTS = "experiments"
    INTEGRATIONS = "integrations"
    CATALOGS = "catalogs"


DEFAULT_DENIED_MESSAGE = "No tienes permiso para realizar esta acción."
INACTIVE_PROFILE_MESSAGE = "La solicitud requiere un perfil de plataforma activo."
ADMINISTRATOR_ONLY_MESSAGE = "Solo el administrador puede realizar esta acción."


def require_active_profile(account):
    """Return the active platform user of ``account`` or raise 401."""
    profile = get_profile(account)
    if profile is None or not profile.is_active:
        raise NotAuthenticated(INACTIVE_PROFILE_MESSAGE)
    return profile


def granted_permissions(profile):
    """Permissions that the profile's role grants, or none when the role is inactive."""
    return Permission.objects.filter(roles__pk=profile.role_id, roles__is_active=True)


def effective_permission_codes(account):
    """Sorted ``resource.operation`` codes the account may use right now."""
    profile = require_active_profile(account)
    permissions = Permission.objects.all() if account.is_superuser else granted_permissions(profile)
    return sorted(permissions.values_list("code", flat=True))


def can(account, resource, operation):
    """Return True when ``account`` may perform ``operation`` on ``resource``.

    Raises 401 when the account has no active platform user.
    """
    profile = require_active_profile(account)
    if account.is_superuser:
        return True
    return granted_permissions(profile).filter(resource=resource, operation=operation).exists()


def can_any(account, grants):
    """Return True when ``account`` holds at least one of the ``(resource, operation)`` grants."""
    return any(can(account, resource, operation) for resource, operation in grants)


class HasRolePermission(BasePermission):
    """Allow the request only if the user may perform the operation on the view's resource.

    Views declare the resource they expose with ``permission_resource`` (a tuple of
    resources requires the operation on all of them), may map an HTTP method to a
    specific operation with ``permission_operations`` (for example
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
        resources = resource if isinstance(resource, tuple) else (resource,)

        # Also enforced by PlatformJWTAuthentication; checked again here so other
        # authentication paths (sessions, force_authenticate) cannot skip it.
        require_active_profile(request.user)

        operations = getattr(view, "permission_operations", {})
        operation = operations.get(request.method, METHOD_OPERATIONS.get(request.method))
        messages = getattr(view, "permission_denied_messages", {})
        self.message = messages.get(operation, DEFAULT_DENIED_MESSAGE)
        if operation is None:
            return False

        return all(can(request.user, item, operation) for item in resources)


class HasActiveProfile(BasePermission):
    """Allow any authenticated account with an active platform user.

    For read-only data that authorized components need, such as catalog selectors.
    """

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        require_active_profile(request.user)
        return True


class IsAdministrator(BasePermission):
    """Allow the request only to the administrator (a Django superuser with an active profile).

    Protects the resources that are exclusive to the administrator: users, roles and
    configuration. Put this class after ``IsAuthenticated`` so anonymous requests get 401.
    """

    message = ADMINISTRATOR_ONLY_MESSAGE

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        require_active_profile(request.user)
        return bool(request.user.is_superuser)
