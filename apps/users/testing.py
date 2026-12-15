"""Test helpers shared by the API test suites."""

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from .models import Role, User


def ensure_administrator_role():
    """Restore the seeded role for tests that run after a database flush."""
    Role.objects.get_or_create(
        code=User.UserRole.ADMINISTRATOR,
        defaults={"name": "Administrator"},
    )


class AuthenticatedAPITestCase(APITestCase):
    """API test case whose client is already logged in as an administrator.

    Endpoints are protected by default (S2-07) and authorized by role; suites that
    test business rules rather than authentication or permissions start from an
    authenticated client whose platform user has the administrator role.
    """

    role = User.UserRole.ADMINISTRATOR

    def setUp(self):
        super().setUp()
        self.account = get_user_model().objects.create_user(username="api-tester")
        self.profile = User.objects.create(
            name="API Tester",
            email="api-tester@example.com",
            role_id=self.role,
            account=self.account,
        )
        self.client.force_authenticate(user=self.account)
