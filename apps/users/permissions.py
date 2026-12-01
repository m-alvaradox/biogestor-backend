"""Role-based authorization for the REST API."""

from django.core.exceptions import ImproperlyConfigured
from rest_framework.permissions import BasePermission

METHOD_ACTIONS = {
    "GET": "view",
    "HEAD": "view",
    "OPTIONS": "view",
    "POST": "create",
    "PUT": "update",
    "PATCH": "update",
    "DELETE": "delete",
}


class HasRolePermission(BasePermission):
    """Allow the request only if the user's role has the resource + action permission.

    Usage in a view:
        permission_classes = [IsAuthenticated, HasRolePermission]
        permission_resource = "datasets"
        permission_action_map = {"POST": "approve"}  # optional, non-CRUD operations

    Not authenticated -> 401 (DRF). Authenticated without permission -> 403.
    """

    message = "Tu rol no tiene permiso para realizar esta operación."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False

        resource = getattr(view, "permission_resource", None)
        if not resource:
            raise ImproperlyConfigured(
                f"{view.__class__.__name__} debe definir 'permission_resource'."
            )

        action = self.get_action(request, view)
        if action is None:
            return False

        return user.has_access(resource, action)

    @staticmethod
    def get_action(request, view):
        action_map = getattr(view, "permission_action_map", {})
        view_action = getattr(view, "action", None)
        if view_action and view_action in action_map:
            return action_map[view_action]
        if request.method in action_map:
            return action_map[request.method]
        return METHOD_ACTIONS.get(request.method)
