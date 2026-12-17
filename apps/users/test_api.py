from django.urls import reverse

from .models import User
from .testing import AuthenticatedAPITestCase


class UserListEndpointTests(AuthenticatedAPITestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("user-list")

    def other_users(self, response):
        """Listed users except the authenticated tester created by the base class."""
        return [item for item in response.json() if item["id"] != self.profile.id]

    def test_returns_empty_list_when_there_are_no_other_users(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.other_users(response), [])

    def test_returns_full_user_fields_to_superuser(self):
        self.account.is_superuser = True
        self.account.save(update_fields=["is_superuser"])
        user = User.objects.create(
            name="Dra. Ana Lima",
            email="ana@example.com",
            dept="Acuicultura",
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.other_users(response),
            [
                {
                    "id": user.id,
                    "name": "Dra. Ana Lima",
                    "email": "ana@example.com",
                    "role": User.UserRole.ADMINISTRATOR,
                    "dept": "Acuicultura",
                    "status": User.UserStatus.ACTIVE,
                }
            ],
        )

    def test_excludes_inactive_users(self):
        active = User.objects.create(name="Ana Lima", email="ana@example.com")
        User.objects.create(
            name="Carlos Mora",
            email="carlos@example.com",
            status=User.UserStatus.INACTIVE,
        )

        response = self.client.get(self.url)

        self.assertEqual([item["id"] for item in self.other_users(response)], [active.id])

    def test_orders_by_name(self):
        for name, email in [
            ("Marta Ruiz", "marta@example.com"),
            ("Ana Lima", "ana@example.com"),
            ("Luis Vera", "luis@example.com"),
        ]:
            User.objects.create(name=name, email=email)

        response = self.client.get(self.url)

        self.assertEqual(
            [item["name"] for item in self.other_users(response)],
            ["Ana Lima", "Luis Vera", "Marta Ruiz"],
        )

    def test_rejects_unsupported_write_methods(self):
        user = User.objects.create(name="Ana Lima", email="ana@example.com")

        for method in ["put", "patch", "delete"]:
            with self.subTest(method=method):
                response = getattr(self.client, method)(self.url, {"name": "Otro"})

                self.assertEqual(response.status_code, 405)
        self.assertEqual(User.objects.count(), 2)
        self.assertEqual(User.objects.get(pk=user.pk).name, "Ana Lima")
