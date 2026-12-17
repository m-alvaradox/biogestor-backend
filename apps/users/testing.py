"""Test helpers shared by the API test suites."""

from importlib import import_module

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from .models import Permission, Role, User

_seed = import_module("apps.users.migrations.0004_profile_role")


def ensure_administrator_role():
    """Restore the seeded role, permissions and grants for tests that run after a flush."""
    role, _ = Role.objects.get_or_create(
        code=User.UserRole.ADMINISTRATOR,
        defaults={"name": "Administrator"},
    )
    for resource, operations in _seed.RESOURCE_OPERATIONS.items():
        for operation in operations:
            permission, _ = Permission.objects.get_or_create(
                code=f"{resource}.{operation}",
                defaults={
                    "name": f"{operation} {resource}",
                    "resource": resource,
                    "operation": operation,
                },
            )
            if operation in _seed.LEGACY_ADMIN_GRANTS.get(resource, ()):
                role.permissions.add(permission)
    return role


class AuthenticatedAPITestCase(APITestCase):
    """API test case whose client is already logged in as an administrator.

    Endpoints are protected by default (S2-07) and authorized by role; suites that
    test business rules rather than authentication or permissions start from an
    authenticated client whose platform user has the administrator role.
    """

    role = User.UserRole.ADMINISTRATOR

    def setUp(self):
        super().setUp()
        ensure_administrator_role()
        self.account = get_user_model().objects.create_user(username="api-tester")
        self.profile = User.objects.create(
            name="API Tester",
            email="api-tester@example.com",
            role_id=self.role,
            account=self.account,
        )
        self.client.force_authenticate(user=self.account)
