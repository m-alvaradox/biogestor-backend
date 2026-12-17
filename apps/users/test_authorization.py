"""S4-06: effective authorization read from the stored role grants on every request."""

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from apps.catalogs.models import OrganizationSettings

from .models import Permission, Role, User
from .testing import ensure_administrator_role

DATASETS = reverse("dataset-list")
MODELS = reverse("model-list")


def grant(role, *codes):
    role.permissions.add(*Permission.objects.filter(code__in=codes))


class AuthorizationTestCase(APITestCase):
    def setUp(self):
        self.admin_role = ensure_administrator_role()
        self.role = Role.objects.create(code="analyst", name="Analista")

    def create_profile(self, username, *, role=None, superuser=False, **fields):
        accounts = get_user_model().objects
        create = accounts.create_superuser if superuser else accounts.create_user
        account = create(username=username, password=None)
        return User.objects.create(
            name=username.title(),
            email=f"{username}@example.com",
            role=role or self.role,
            account=account,
            **fields,
        )

    def use_token(self, profile):
        token = AccessToken.for_user(profile.account)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")


class EffectivePermissionTests(AuthorizationTestCase):
    def setUp(self):
        super().setUp()
        self.profile = self.create_profile("analyst")
        self.use_token(self.profile)

    def test_permission_change_applies_on_the_next_request(self):
        self.assertEqual(self.client.get(DATASETS).status_code, 403)

        grant(self.role, "datasets.view")
        self.assertEqual(self.client.get(DATASETS).status_code, 200)

        self.role.permissions.clear()
        self.assertEqual(self.client.get(DATASETS).status_code, 403)

    def test_role_change_applies_on_the_next_request(self):
        self.assertEqual(self.client.get(MODELS).status_code, 403)

        self.profile.role = self.admin_role
        self.profile.save(update_fields=["role"])

        self.assertEqual(self.client.get(MODELS).status_code, 200)

    def test_inactive_role_grants_nothing(self):
        grant(self.role, "datasets.view")
        self.role.is_active = False
        self.role.save(update_fields=["is_active"])

        response = self.client.get(DATASETS)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["detail"], "No tienes permiso para realizar esta acción.")

    def test_deactivated_profile_is_rejected_on_the_next_request(self):
        grant(self.role, "datasets.view")
        self.assertEqual(self.client.get(DATASETS).status_code, 200)

        self.profile.status = User.UserStatus.INACTIVE
        self.profile.save(update_fields=["status"])

        self.assertEqual(self.client.get(DATASETS).status_code, 401)

    def test_invalid_token_returns_401(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer no-es-un-token")

        self.assertEqual(self.client.get(DATASETS).status_code, 401)

    def test_operation_is_checked_per_method(self):
        grant(self.role, "models.view")

        self.assertEqual(self.client.get(MODELS).status_code, 200)
        self.assertEqual(self.client.post(MODELS, {}, format="json").status_code, 403)

    def test_model_versions_have_their_own_grant(self):
        admin = self.create_profile("owner", role=self.admin_role)
        self.use_token(admin)
        created = self.client.post(
            MODELS,
            {
                "slug": "biomasa",
                "name": "Biomasa",
                "type_id": "882c3744-9ac7-5324-bc90-00510a2a7865",
                "owner_id": admin.pk,
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content.decode())
        versions = reverse("model-version-list", args=[created.json()["id"]])
        self.use_token(self.profile)
        grant(self.role, "models.view")

        self.assertEqual(self.client.get(versions).status_code, 403)
        grant(self.role, "model_versions.view")
        self.assertEqual(self.client.get(versions).status_code, 200)

    def test_superuser_has_full_access_without_grants(self):
        superuser = self.create_profile("root", superuser=True)
        self.use_token(superuser)

        self.assertEqual(self.client.get(DATASETS).status_code, 200)
        self.assertEqual(self.client.get(MODELS).status_code, 200)
        self.assertEqual(self.client.get(reverse("role-list")).status_code, 200)

    def test_current_user_exposes_effective_permissions(self):
        grant(self.role, "datasets.view", "models.view")

        me = self.client.get(reverse("auth-me")).json()

        self.assertEqual(me["permissions"], ["datasets.view", "models.view"])
        self.assertFalse(me["is_superuser"])
        self.role.permissions.clear()
        self.assertEqual(self.client.get(reverse("auth-me")).json()["permissions"], [])

        superuser = self.create_profile("root", superuser=True)
        self.use_token(superuser)
        me = self.client.get(reverse("auth-me")).json()
        self.assertTrue(me["is_superuser"])
        self.assertEqual(len(me["permissions"]), Permission.objects.count())


class CatalogAndSelectorAccessTests(AuthorizationTestCase):
    def setUp(self):
        super().setUp()
        self.profile = self.create_profile("analyst")
        self.use_token(self.profile)

    def test_catalog_selectors_are_available_to_any_active_profile(self):
        url = reverse("catalog-entry-list", args=["dataset_type"])

        self.assertEqual(self.client.get(url).status_code, 200)

        self.client.credentials()
        self.assertEqual(self.client.get(url).status_code, 401)

    def test_quick_creation_requires_catalogs_create_inline(self):
        url = reverse("catalog-entry-list", args=["dataset_type"])

        self.assertEqual(self.client.post(url, {"name": "Lidar"}, format="json").status_code, 403)
        grant(self.role, "catalogs.create_inline")
        self.assertEqual(self.client.post(url, {"name": "Lidar"}, format="json").status_code, 201)

    def test_owner_selector_requires_a_registration_grant(self):
        url = reverse("user-list")
        grant(self.role, "datasets.view")

        self.assertEqual(self.client.get(url).status_code, 403)
        grant(self.role, "models.create")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn({"id": self.profile.pk, "name": self.profile.name}, response.json())
        for profile in response.json():
            self.assertEqual(set(profile), {"id", "name"})


class AdministratorOnlyResourceTests(AuthorizationTestCase):
    def test_exclusive_resources_reject_every_role_but_the_superuser(self):
        urls = [
            reverse("role-list"),
            reverse("role-detail", args=["administrator"]),
            reverse("permission-list"),
            reverse("organization-settings"),
        ]
        # The administrator role, without the superuser flag, holds every delegable grant.
        grant(self.admin_role, *Permission.objects.values_list("code", flat=True))
        member = self.create_profile("member", role=self.admin_role)
        superuser = self.create_profile("root", superuser=True)

        for url in urls:
            with self.subTest(url=url):
                self.client.credentials()
                self.assertEqual(self.client.get(url).status_code, 401)
                self.use_token(member)
                self.assertEqual(self.client.get(url).status_code, 403)
                self.use_token(superuser)
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_inactive_superuser_is_rejected(self):
        superuser = self.create_profile("root", superuser=True, status=User.UserStatus.INACTIVE)
        self.use_token(superuser)

        self.assertEqual(self.client.get(reverse("role-list")).status_code, 401)
        self.assertEqual(OrganizationSettings.objects.get().name, "BioDynamics")


class RoleApiTests(AuthorizationTestCase):
    def setUp(self):
        super().setUp()
        self.use_token(self.create_profile("root", superuser=True))

    def test_lists_permissions_and_roles(self):
        permissions = self.client.get(reverse("permission-list")).json()["items"]
        roles = self.client.get(reverse("role-list")).json()["items"]

        self.assertEqual(len(permissions), 25)
        self.assertIn(
            {
                "code": "catalogs.create_inline",
                "name": "Create inline catalogs",
                "resource": "catalogs",
                "operation": "create_inline",
            },
            permissions,
        )
        administrator = next(role for role in roles if role["code"] == "administrator")
        self.assertEqual(len(administrator["permissions"]), 16)

    def test_creates_a_role_with_permissions(self):
        response = self.client.post(
            reverse("role-list"),
            {
                "code": "data_engineer",
                "name": "Ingeniero de datos",
                "description": "Registra datasets.",
                "permissions": ["datasets.view", "datasets.create"],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.content.decode())
        role = Role.objects.get(pk="data_engineer")
        self.assertTrue(role.is_active)
        self.assertEqual(
            set(role.permissions.values_list("code", flat=True)),
            {"datasets.view", "datasets.create"},
        )

    def test_rejects_invalid_roles(self):
        cases = [
            {"code": "analyst", "name": "Otro"},
            {"code": "otro", "name": "Analista"},
            {"code": "Con Espacios", "name": "Inválido"},
            {"code": "x", "name": "Corto"},
            {"code": "nuevo", "name": "Nuevo", "permissions": ["datasets.export"]},
            {"name": "Sin código"},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                response = self.client.post(reverse("role-list"), payload, format="json")
                self.assertEqual(response.status_code, 422, response.content.decode())
        self.assertEqual(Role.objects.count(), 2)

    def test_patch_replaces_permissions_and_keeps_the_code(self):
        grant(self.role, "datasets.view", "models.view")
        url = reverse("role-detail", args=["analyst"])

        response = self.client.patch(
            url, {"permissions": ["dataset_versions.view"], "is_active": False}, format="json"
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(response.json()["permissions"], ["dataset_versions.view"])
        self.assertFalse(response.json()["is_active"])
        renamed = self.client.patch(url, {"code": "otro"}, format="json")
        self.assertEqual(renamed.status_code, 422)
        self.assertTrue(Role.objects.filter(pk="analyst").exists())

    def test_unknown_role_returns_404(self):
        url = reverse("role-detail", args=["missing"])

        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.patch(url, {}, format="json").status_code, 404)
