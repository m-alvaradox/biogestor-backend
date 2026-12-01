"""Tests de autenticación JWT y permisos por rol."""

from itertools import count

from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, APITestCase, force_authenticate
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from apps.datasets.models import Dataset

from .models import AccessPermission, Role, User
from .permission_matrix import ACTIONS, INITIAL_MATRIX, RESOURCES, ROLES, apply_initial_matrix
from .permissions import HasRolePermission

PASSWORD = "Clave-de-prueba-123"
_numbers = count(1)


def create_user(role_code="data_scientist", status=User.UserStatus.ACTIVE, password=PASSWORD):
    number = next(_numbers)
    user = User(
        name=f"Usuario {number}",
        email=f"usuario{number}@example.com",
        role_id=role_code,
        status=status,
    )
    user.set_password(password)
    user.save()
    return user


class ProtectedDatasetView(APIView):
    permission_classes = [IsAuthenticated, HasRolePermission]
    permission_resource = "datasets"

    def get(self, request):
        return Response({"ok": True})

    def delete(self, request):
        return Response(status=204)


class ApproveModelView(APIView):
    permission_classes = [IsAuthenticated, HasRolePermission]
    permission_resource = "models"
    permission_action_map = {"POST": "approve"}

    def post(self, request):
        return Response({"approved": True})


class ViewWithoutResource(APIView):
    permission_classes = [IsAuthenticated, HasRolePermission]

    def get(self, request):
        return Response({"ok": True})


class InitialMatrixTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        apply_initial_matrix(Role, AccessPermission)

    def test_every_role_and_permission_is_loaded(self):
        self.assertEqual(Role.objects.count(), len(ROLES))
        self.assertEqual(AccessPermission.objects.count(), len(RESOURCES) * len(ACTIONS))

    def test_each_role_has_only_the_operations_of_the_matrix(self):
        for role_code in ROLES:
            user = create_user(role_code)
            allowed = INITIAL_MATRIX.get(role_code, {})
            for resource in RESOURCES:
                for action in ACTIONS:
                    expected = action in allowed.get(resource, [])
                    with self.subTest(role=role_code, resource=resource, action=action):
                        self.assertEqual(user.has_access(resource, action), expected)

    def test_loading_the_matrix_twice_does_not_duplicate(self):
        apply_initial_matrix(Role, AccessPermission)

        self.assertEqual(Role.objects.count(), len(ROLES))
        self.assertEqual(AccessPermission.objects.count(), len(RESOURCES) * len(ACTIONS))


class HasRolePermissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        apply_initial_matrix(Role, AccessPermission)

    def setUp(self):
        self.factory = APIRequestFactory()

    def call(self, view_class, method, user=None):
        request = getattr(self.factory, method)("/fake/")
        if user is not None:
            force_authenticate(request, user=user)
        return view_class.as_view()(request)

    def test_returns_401_without_authentication(self):
        response = self.call(ProtectedDatasetView, "get")

        self.assertEqual(response.status_code, 401)

    def test_administrator_can_delete_datasets(self):
        response = self.call(ProtectedDatasetView, "delete", create_user("administrator"))

        self.assertEqual(response.status_code, 204)

    def test_data_engineer_cannot_delete_datasets(self):
        response = self.call(ProtectedDatasetView, "delete", create_user("data_engineer"))

        self.assertEqual(response.status_code, 403)

    def test_product_owner_can_approve_models(self):
        response = self.call(ApproveModelView, "post", create_user("product_owner"))

        self.assertEqual(response.status_code, 200)

    def test_data_engineer_cannot_approve_models(self):
        response = self.call(ApproveModelView, "post", create_user("data_engineer"))

        self.assertEqual(response.status_code, 403)

    def test_view_without_resource_is_a_configuration_error(self):
        with self.assertRaises(ImproperlyConfigured):
            self.call(ViewWithoutResource, "get", create_user("administrator"))


@override_settings(DEBUG=True)
class DatasetEndpointPermissionTests(APITestCase):
    """Endpoint real de datasets con tokens JWT reales."""

    @classmethod
    def setUpTestData(cls):
        apply_initial_matrix(Role, AccessPermission)

    def setUp(self):
        self.url = reverse("dataset-list")
        self.payload = {"name": "Dataset de prueba", "type": "audio"}

    def login_as(self, user):
        token = RefreshToken.for_user(user).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    # --- 401 --------------------------------------------------------------
    def test_without_token_returns_401(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 401)
        self.assertIn("Bearer", response["WWW-Authenticate"])

    def test_invalid_token_returns_401(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer token-invalido")

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 401)

    def test_inactive_user_returns_401(self):
        user = create_user("data_engineer")
        self.login_as(user)
        User.objects.filter(pk=user.pk).update(status=User.UserStatus.INACTIVE)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 401)

    def test_deleted_user_returns_401(self):
        user = create_user("data_engineer")
        self.login_as(user)
        user.delete()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 401)

    # --- Acceso permitido -------------------------------------------------
    def test_every_role_can_list_datasets(self):
        for role_code in ROLES:
            with self.subTest(role=role_code):
                self.login_as(create_user(role_code))

                response = self.client.get(self.url)

                self.assertEqual(response.status_code, 200)

    def test_data_engineer_can_create_dataset(self):
        self.login_as(create_user("data_engineer"))

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, 201, response.content.decode())
        self.assertEqual(Dataset.objects.count(), 1)

    def test_administrator_can_create_dataset(self):
        self.login_as(create_user("administrator"))

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, 201, response.content.decode())

    # --- 403 --------------------------------------------------------------
    def test_roles_without_create_permission_get_403(self):
        for role_code in ["product_owner", "ml_operator", "data_scientist"]:
            with self.subTest(role=role_code):
                self.login_as(create_user(role_code))

                response = self.client.post(self.url, self.payload, format="json")

                self.assertEqual(response.status_code, 403)
        self.assertEqual(Dataset.objects.count(), 0)

    def test_inactive_role_returns_403(self):
        Role.objects.filter(code="data_engineer").update(is_active=False)
        self.login_as(create_user("data_engineer"))

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_revoked_permission_applies_without_code_changes(self):
        Role.objects.get(code="data_engineer").permissions.remove(
            AccessPermission.objects.get(resource="datasets", action="create")
        )
        self.login_as(create_user("data_engineer"))

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, 403)

    def test_granted_permission_applies_without_code_changes(self):
        Role.objects.get(code="data_scientist").permissions.add(
            AccessPermission.objects.get(resource="datasets", action="create")
        )
        self.login_as(create_user("data_scientist"))

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, 201, response.content.decode())


class LoginEndpointTests(APITestCase):
    def setUp(self):
        self.url = reverse("auth-token")
        self.user = create_user("data_scientist")

    def test_returns_tokens_with_valid_credentials(self):
        response = self.client.post(
            self.url, {"email": self.user.email, "password": PASSWORD}, format="json"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"access", "refresh"})

    def test_token_from_login_gives_access_to_datasets(self):
        tokens = self.client.post(
            self.url, {"email": self.user.email, "password": PASSWORD}, format="json"
        ).json()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

        response = self.client.get(reverse("dataset-list"))

        self.assertEqual(response.status_code, 200)

    def test_wrong_password_returns_401(self):
        response = self.client.post(
            self.url, {"email": self.user.email, "password": "incorrecta"}, format="json"
        )

        self.assertEqual(response.status_code, 401)

    def test_unknown_email_returns_401(self):
        response = self.client.post(
            self.url, {"email": "nadie@example.com", "password": PASSWORD}, format="json"
        )

        self.assertEqual(response.status_code, 401)

    def test_inactive_user_cannot_log_in(self):
        inactive = create_user("administrator", status=User.UserStatus.INACTIVE)

        response = self.client.post(
            self.url, {"email": inactive.email, "password": PASSWORD}, format="json"
        )

        self.assertEqual(response.status_code, 401)

    def test_missing_fields_return_400(self):
        response = self.client.post(self.url, {}, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.json())
        self.assertIn("password", response.json())


class TokenRefreshEndpointTests(APITestCase):
    def setUp(self):
        self.url = reverse("auth-token-refresh")
        self.user = create_user("data_scientist")

    def test_returns_new_access_token(self):
        refresh = str(RefreshToken.for_user(self.user))

        response = self.client.post(self.url, {"refresh": refresh}, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())

    def test_invalid_refresh_token_returns_401(self):
        response = self.client.post(self.url, {"refresh": "no-es-un-token"}, format="json")

        self.assertEqual(response.status_code, 401)

    def test_inactive_user_cannot_refresh(self):
        refresh = str(RefreshToken.for_user(self.user))
        User.objects.filter(pk=self.user.pk).update(status=User.UserStatus.INACTIVE)

        response = self.client.post(self.url, {"refresh": refresh}, format="json")

        self.assertEqual(response.status_code, 401)
