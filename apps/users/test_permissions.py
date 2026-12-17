"""Role-based permission tests: allowed and denied access per role and operation."""

from datetime import timedelta
from unittest import mock
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework.generics import GenericAPIView
from rest_framework.test import APIRequestFactory, APITestCase, force_authenticate
from rest_framework_simplejwt.tokens import AccessToken

from apps.datasets.models import Dataset, DatasetVersion
from apps.datasets.views import DatasetListView

from . import permissions
from .models import Role, User
from .permissions import (
    ALL_OPERATIONS,
    INACTIVE_PROFILE_MESSAGE,
    METHOD_OPERATIONS,
    PERMISSION_MATRIX,
    HasRolePermission,
    Operation,
    Resource,
    role_can,
)

FORBIDDEN = "No tienes permiso para realizar esta acción."
VERSION_FORBIDDEN = "El registro requiere un perfil de administrador activo."
ALLOWED_BUCKET = "biogestor-pruebas"
# A role that exists in no matrix entry: stands for any future role not yet granted.
RESEARCHER = "researcher"
MISSING_PK = 999999


def create_profile(username, role=User.UserRole.ADMINISTRATOR, **fields):
    """Create a Django account and its linked platform user with the given role."""
    email = f"{username}@example.com"
    account = get_user_model().objects.create_user(username=username, email=email)
    Role.objects.get_or_create(code=role, defaults={"name": role.title()})
    return User.objects.create(name=username, email=email, role_id=role, account=account, **fields)


class PermissionMatrixTests(SimpleTestCase):
    def test_every_defined_role_has_an_entry(self):
        self.assertEqual(set(PERMISSION_MATRIX), set(User.UserRole.values))

    def test_administrator_has_every_operation_on_every_resource(self):
        for resource in [
            Resource.DATASETS,
            Resource.DATASET_VERSIONS,
            Resource.USERS,
        ]:
            for operation in ALL_OPERATIONS:
                with self.subTest(resource=resource, operation=operation):
                    self.assertTrue(role_can(User.UserRole.ADMINISTRATOR, resource, operation))

    def test_catalogs_allow_only_read_and_quick_creation_for_administrators(self):
        self.assertEqual(
            PERMISSION_MATRIX[User.UserRole.ADMINISTRATOR][Resource.CATALOGS],
            {Operation.VIEW, Operation.CREATE_INLINE},
        )

    def test_denies_unknown_role_resource_and_operation(self):
        self.assertFalse(role_can(RESEARCHER, Resource.DATASETS, Operation.VIEW))
        self.assertFalse(role_can(User.UserRole.ADMINISTRATOR, "models", Operation.VIEW))
        self.assertFalse(role_can(User.UserRole.ADMINISTRATOR, Resource.DATASETS, "export"))

    def test_http_methods_map_to_operations(self):
        self.assertEqual(
            METHOD_OPERATIONS,
            {
                "GET": Operation.VIEW,
                "HEAD": Operation.VIEW,
                "OPTIONS": Operation.VIEW,
                "POST": Operation.CREATE,
                "PUT": Operation.UPDATE,
                "PATCH": Operation.UPDATE,
                "DELETE": Operation.DELETE,
            },
        )

    def test_view_without_resource_is_a_configuration_error(self):
        class UnconfiguredView(GenericAPIView):
            pass

        request = APIRequestFactory().get("/")
        request.user = mock.Mock(is_authenticated=True)

        with self.assertRaises(ImproperlyConfigured):
            HasRolePermission().has_permission(request, UnconfiguredView())


# Dataset write endpoints are only exposed with DEBUG (see apps.datasets.views).
@override_settings(DEBUG=True)
class PermissionAPITestCase(APITestCase):
    def setUp(self):
        super().setUp()
        self.dataset = Dataset.objects.create(
            name="Cantos de tilapia",
            type=Dataset.DatasetType.AUDIO,
        )
        self.list_url = reverse("dataset-list")
        self.detail_url = reverse("dataset-detail", args=[self.dataset.pk])

    def protected_operations(self):
        """(operation, method, url, payload) for every protected operation."""
        return [
            ("datasets:view-list", "get", self.list_url, None),
            ("datasets:view-detail", "get", self.detail_url, None),
            ("datasets:create", "post", self.list_url, {"name": "Fotos", "type": "image"}),
            ("datasets:update-put", "put", self.detail_url, {"name": "Cantos v2", "type": "audio"}),
            ("datasets:update-patch", "patch", self.detail_url, {"name": "Cantos v3"}),
            ("datasets:delete", "delete", self.detail_url, None),
            ("users:view-list", "get", reverse("user-list"), None),
        ]

    def call(self, method, url, data=None):
        if method == "get":
            return self.client.get(url)
        return getattr(self.client, method)(url, data, format="json")

    def use_token(self, profile, lifetime=None):
        token = AccessToken.for_user(profile.account)
        if lifetime is not None:
            token.set_exp(lifetime=lifetime)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    def assert_dataset_untouched(self):
        self.assertEqual(Dataset.objects.count(), 1)
        self.dataset.refresh_from_db()
        self.assertEqual(self.dataset.name, "Cantos de tilapia")

    def assert_forbidden(self, response):
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["detail"], FORBIDDEN)


class AdministratorAccessTests(PermissionAPITestCase):
    """A-: the administrator role is allowed every operation."""

    def setUp(self):
        super().setUp()
        self.use_token(create_profile("admin"))

    def test_administrator_is_allowed_every_operation(self):
        expected = {
            "A-01": 200,
            "A-02": 200,
            "A-03": 201,
            "A-04": 200,
            "A-05": 200,
            "A-06": 204,
            "A-07": 200,
        }
        # Delete runs last among the dataset operations, so the others find the dataset.
        for case, (operation, method, url, data) in zip(expected, self.protected_operations()):
            with self.subTest(case=case, operation=operation):
                self.assertEqual(self.call(method, url, data).status_code, expected[case])

        self.assertFalse(Dataset.objects.filter(pk=self.dataset.pk).exists())
        self.assertTrue(Dataset.objects.filter(name="Fotos").exists())

    def test_a08_current_user_endpoint(self):
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 200)

    def test_a09_missing_dataset_returns_404(self):
        url = reverse("dataset-detail", args=[MISSING_PK])

        self.assertEqual(self.client.get(url).status_code, 404)


class UnauthenticatedAccessTests(PermissionAPITestCase):
    """N- and T-: without a valid token every protected endpoint returns 401."""

    def assert_unauthorized(self, response):
        self.assertEqual(response.status_code, 401)
        self.assertIn("Bearer", response["WWW-Authenticate"])

    def test_requests_without_token_return_401(self):
        cases = ["N-01", "N-02", "N-03", "N-04", "N-05", "N-06", "N-07"]
        for case, (operation, method, url, data) in zip(cases, self.protected_operations()):
            with self.subTest(case=case, operation=operation):
                self.assert_unauthorized(self.call(method, url, data))

        self.assert_dataset_untouched()

    def test_n08_current_user_without_token_returns_401(self):
        self.assert_unauthorized(self.client.get(reverse("auth-me")))

    def test_t01_malformed_token_returns_401(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer no-es-un-token")

        self.assert_unauthorized(self.client.get(self.list_url))

    def test_t02_expired_token_returns_401(self):
        self.use_token(create_profile("admin"), lifetime=timedelta(seconds=-1))

        self.assert_unauthorized(self.client.get(self.list_url))

    def test_t03_token_of_account_without_platform_user_returns_401(self):
        account = get_user_model().objects.create_user(username="sin-perfil")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(account)}")

        self.assert_unauthorized(self.client.get(self.list_url))

    def test_t04_token_of_inactive_user_returns_401(self):
        self.use_token(create_profile("inactivo", status=User.UserStatus.INACTIVE))

        self.assert_unauthorized(self.client.get(self.list_url))


class RoleWithoutPermissionTests(PermissionAPITestCase):
    """R-: an authenticated user whose role is not in the matrix gets 403."""

    def setUp(self):
        super().setUp()
        self.use_token(create_profile("investigador", role=RESEARCHER))

    def test_role_without_permissions_is_denied_every_operation(self):
        cases = ["R-01", "R-02", "R-03", "R-04", "R-05", "R-06", "R-07"]
        for case, (operation, method, url, data) in zip(cases, self.protected_operations()):
            with self.subTest(case=case, operation=operation):
                self.assert_forbidden(self.call(method, url, data))

        self.assert_dataset_untouched()

    def test_r08_current_user_endpoint_is_allowed_for_any_role(self):
        response = self.client.get(reverse("auth-me"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["role"], RESEARCHER)

    def test_r09_missing_dataset_returns_403_not_404(self):
        url = reverse("dataset-detail", args=[MISSING_PK])

        self.assert_forbidden(self.client.get(url))


class PermissionPerOperationTests(PermissionAPITestCase):
    """O-: a role allowed only to view datasets is denied every other operation."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(
            permissions.PERMISSION_MATRIX,
            {RESEARCHER: {Resource.DATASETS: frozenset({Operation.VIEW})}},
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.use_token(create_profile("investigador", role=RESEARCHER))

    def test_allows_only_the_granted_operation(self):
        expected = {
            "O-01": 200,
            "O-02": 200,
            "O-03": 403,
            "O-04": 403,
            "O-05": 403,
            "O-06": 403,
            "O-07": 403,
        }
        for case, (operation, method, url, data) in zip(expected, self.protected_operations()):
            with self.subTest(case=case, operation=operation):
                response = self.call(method, url, data)

                self.assertEqual(response.status_code, expected[case])
                if expected[case] == 403:
                    self.assertEqual(response.json()["detail"], FORBIDDEN)

        self.assert_dataset_untouched()


class PlatformUserStateTests(PermissionAPITestCase):
    """S-: authentication paths that bypass the JWT checks still require an active profile."""

    def test_s01_account_without_platform_user_returns_401(self):
        account = get_user_model().objects.create_user(username="sin-perfil")
        self.client.force_authenticate(user=account)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], INACTIVE_PROFILE_MESSAGE)

    def test_s02_inactive_platform_user_returns_401(self):
        profile = create_profile("inactivo", status=User.UserStatus.INACTIVE)
        self.client.force_authenticate(user=profile.account)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], INACTIVE_PROFILE_MESSAGE)

    def test_s03_unknown_http_method_is_denied(self):
        profile = create_profile("admin")
        request = APIRequestFactory().generic("TRACE", self.list_url)
        force_authenticate(request, user=profile.account)

        response = DatasetListView.as_view()(request)

        self.assertEqual(response.status_code, 403)


@override_settings(DATASET_VERSION_ALLOWED_S3_BUCKETS=[ALLOWED_BUCKET])
class DatasetVersionPermissionTests(PermissionAPITestCase):
    """V-: dataset version endpoints apply the same matrix (resource dataset_versions)."""

    def setUp(self):
        super().setUp()
        self.versions_url = reverse("dataset-version-list", args=[self.dataset.pk])
        self.detail_url = reverse("dataset-version-detail", args=[self.dataset.pk, uuid4()])
        self.payload = {
            "version_number": 1,
            "storage_uri": f"s3://{ALLOWED_BUCKET}/cantos/v1/audio.wav",
            "checksum": "a" * 64,
            "metadata": {},
        }

    def post_version(self):
        return self.client.post(self.versions_url, self.payload, format="json")

    def test_administrator_can_list_register_and_read_versions(self):
        self.use_token(create_profile("admin"))

        with self.subTest(case="V-01"):
            self.assertEqual(self.client.get(self.versions_url).status_code, 200)

        created = self.post_version()
        with self.subTest(case="V-02"):
            self.assertEqual(created.status_code, 201)

        detail_url = reverse("dataset-version-detail", args=[self.dataset.pk, created.json()["id"]])
        with self.subTest(case="V-03"):
            self.assertEqual(self.client.get(detail_url).status_code, 200)

    def test_requests_without_token_return_401(self):
        with self.subTest(case="V-04"):
            self.assertEqual(self.client.get(self.versions_url).status_code, 401)
        with self.subTest(case="V-05"):
            response = self.post_version()
            self.assertEqual(response.status_code, 401)
            self.assertIn("Bearer", response["WWW-Authenticate"])

        with self.subTest(case="V-08"):
            response = self.client.get(self.detail_url)
            self.assertEqual(response.status_code, 401)
            self.assertIn("Bearer", response["WWW-Authenticate"])

        self.assertFalse(DatasetVersion.objects.exists())

    def test_role_without_permissions_returns_403(self):
        self.use_token(create_profile("investigador", role=RESEARCHER))

        with self.subTest(case="V-06"):
            self.assertEqual(self.client.get(self.versions_url).status_code, 403)
        with self.subTest(case="V-07"):
            response = self.post_version()
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json()["detail"], VERSION_FORBIDDEN)

        with self.subTest(case="V-09"):
            self.assertEqual(self.client.get(self.detail_url).status_code, 403)

        self.assertFalse(DatasetVersion.objects.exists())
