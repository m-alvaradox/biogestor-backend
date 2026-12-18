"""Account lifecycle management and compatibility with the owner selector."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connections
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase, APITransactionTestCase
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from apps.audit.models import AuditLog, AuditResource
from apps.catalogs.models import CatalogEntry
from apps.datasets.models import Dataset, DatasetVersion

from .models import Permission, Role, User

INITIAL_PASSWORD = "Escala!Pasto-62|Tundra"
NEW_PASSWORD = "Eco?Lienzo-91|Cobre"


class AccountManagementTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.role = Role.objects.create(code="account-test", name="Analista de pruebas")
        cls.department = CatalogEntry.objects.create(
            category=CatalogEntry.Category.DEPARTMENT, name="Campo de pruebas"
        )
        cls.administrator = cls.create_profile("platform-root", role=cls.role, superuser=True)

    @staticmethod
    def create_profile(username, *, role, superuser=False):
        accounts = get_user_model().objects
        create = accounts.create_superuser if superuser else accounts.create_user
        account = create(username=username, password=INITIAL_PASSWORD if superuser else None)
        return User.objects.create(
            name=username,
            email=f"{username}@example.com",
            role=role,
            account=account,
        )

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.users_url = reverse("user-list")
        self.admin_list_url = f"{self.users_url}?scope=admin"
        self.authenticate(self.client, self.administrator)

    @staticmethod
    def authenticate(client, profile):
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(profile.account)}")

    @staticmethod
    def login(client, username, password):
        return client.post(
            reverse("auth-login"),
            {"username": username, "password": password},
            format="json",
        )

    def create_account(self, **fields):
        payload = {
            "username": "marine-analyst",
            "name": "Inés Ríos",
            "role": self.role.pk,
            "department_id": str(self.department.pk),
            "password": INITIAL_PASSWORD,
        }
        payload.update(fields)
        return self.client.post(self.users_url, payload, format="json")

    def register_member(self):
        response = self.create_account()
        self.assertEqual(response.status_code, 201, response.content.decode())
        return response.json()["id"]

    def assert_validation_error(self, response, field):
        self.assertEqual(response.status_code, 422, response.content.decode())
        self.assertIn(f"/{field}", {error["field"] for error in response.json()["errors"]})

    def test_creates_multiple_accounts_without_email_and_allows_login(self):
        first = self.create_account()
        second = self.create_account(username="tide-analyst", email=None)
        for response in (first, second):
            with self.subTest(status=response.status_code):
                self.assertEqual(response.status_code, 201, response.content.decode())
                body = response.json()
                self.assertIsNone(body["email"])
                self.assertEqual(body["role"], self.role.pk)
                self.assertEqual(body["department_id"], str(self.department.pk))
                self.assertFalse(body["is_superuser"])
                self.assertNotIn("password", body)

        saved = User.objects.get(pk=first.json()["id"])
        self.assertEqual(saved.account.username, "marine-analyst")
        self.assertEqual(saved.account.email, "")
        self.assertNotEqual(saved.account.password, INITIAL_PASSWORD)
        self.assertTrue(saved.account.check_password(INITIAL_PASSWORD))
        self.assertEqual(
            self.login(APIClient(), "MARINE-ANALYST", INITIAL_PASSWORD).status_code, 200
        )

    def test_rejects_duplicate_usernames_including_case_variants(self):
        self.assertEqual(self.create_account().status_code, 201)
        for username in ("marine-analyst", "MARINE-ANALYST"):
            with self.subTest(username=username):
                self.assert_validation_error(self.create_account(username=username), "username")
        self.assertEqual(
            get_user_model().objects.filter(username__iexact="marine-analyst").count(), 1
        )

    def test_admin_scope_includes_inactive_accounts_and_selector_does_not(self):
        response = self.create_account(status=User.UserStatus.INACTIVE)
        self.assertEqual(response.status_code, 201, response.content.decode())
        profile_id = response.json()["id"]
        detail = self.client.get(reverse("user-detail", args=[profile_id]))
        self.assertEqual(detail.status_code, 200, detail.content.decode())
        self.assertEqual(detail.json()["status"], User.UserStatus.INACTIVE)
        self.assertEqual(detail.json()["username"], "marine-analyst")
        self.assertFalse(User.objects.get(pk=profile_id).account.is_active)

        admin_list = self.client.get(self.admin_list_url)
        self.assertEqual(admin_list.status_code, 200, admin_list.content.decode())
        self.assertIn(profile_id, {item["id"] for item in admin_list.json()["items"]})
        selector = self.client.get(self.users_url)
        self.assertEqual(selector.status_code, 200, selector.content.decode())
        self.assertNotIn(profile_id, {item["id"] for item in selector.json()})
        self.assertEqual(self.client.get(reverse("user-detail", args=[999999])).status_code, 404)

    def test_selector_permission_does_not_grant_account_administration(self):
        self.role.permissions.add(Permission.objects.get(code="datasets.create"))
        member = self.create_profile("ordinary-member", role=self.role)
        operations = [
            ("get", self.admin_list_url),
            ("post", self.users_url),
            ("get", reverse("user-detail", args=[member.pk])),
            ("patch", reverse("user-detail", args=[member.pk])),
            ("post", reverse("user-activate", args=[member.pk])),
            ("post", reverse("user-deactivate", args=[member.pk])),
            ("post", reverse("user-set-password", args=[member.pk])),
        ]
        for method, url in operations:
            with self.subTest(method=method, url=url):
                self.client.credentials()
                self.assertEqual(getattr(self.client, method)(url).status_code, 401)
                self.authenticate(self.client, member)
                self.assertEqual(getattr(self.client, method)(url).status_code, 403)

        response = self.client.get(self.users_url)
        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertIn({"id": member.pk, "name": member.name}, response.json())
        self.assertTrue(all(set(item) == {"id", "name"} for item in response.json()))

    def test_edits_profile_and_account_together_with_valid_catalog_assignments(self):
        profile_id = self.register_member()
        url = reverse("user-detail", args=[profile_id])
        department = CatalogEntry.objects.create(
            category=CatalogEntry.Category.DEPARTMENT, name="Laboratorio de pruebas"
        )
        role = Role.objects.create(code="new-role", name="Personal técnico")
        payload = {
            "username": "marine-lead",
            "name": "Inés Ríos del Mar",
            "email": "marine-lead@example.com",
            "role": role.pk,
            "department_id": str(department.pk),
        }
        response = self.client.patch(url, payload, format="json")
        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual({key: response.json()[key] for key in payload}, payload)
        profile = User.objects.get(pk=profile_id)
        self.assertEqual(profile.account.username, payload["username"])
        self.assertEqual(profile.account.email, payload["email"])
        self.assertEqual(profile.role_id, role.pk)
        self.assertEqual(profile.department_id, department.pk)

        cleared = self.client.patch(url, {"email": None, "department_id": None}, format="json")
        self.assertEqual(cleared.status_code, 200, cleared.content.decode())
        self.assertIsNone(cleared.json()["email"])
        self.assertIsNone(cleared.json()["department_id"])
        profile.account.refresh_from_db()
        self.assertEqual(profile.account.email, "")

    def test_administrative_directory_uses_current_department_names(self):
        profile_id = self.register_member()
        legacy = User.objects.create(name="Perfil histórico", role=self.role, dept="Texto anterior")
        self.department.name = "Departamento actualizado"
        self.department.save(update_fields=["name"])

        listing = self.client.get(self.admin_list_url)
        self.assertEqual(listing.status_code, 200)
        entries = {item["id"]: item for item in listing.json()["items"]}
        self.assertEqual(entries[profile_id]["dept"], self.department.name)
        self.assertEqual(entries[legacy.pk]["dept"], legacy.dept)
        detail = self.client.get(reverse("user-detail", args=[profile_id]))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["dept"], self.department.name)

    def test_rejects_invalid_role_department_password_and_privilege_flags(self):
        role = Role.objects.create(code="disabled-role", name="Archivado", is_active=False)
        other_category = CatalogEntry.objects.create(
            category=CatalogEntry.Category.METRIC_UNIT, name="Unidad de pruebas"
        )
        inactive_department = CatalogEntry.objects.create(
            category=CatalogEntry.Category.DEPARTMENT,
            name="Departamento archivado",
            is_active=False,
        )
        invalid_fields = (
            ("role", role.pk),
            ("department_id", str(other_category.pk)),
            ("department_id", str(inactive_department.pk)),
            ("password", "1234"),
            ("is_superuser", True),
            ("is_staff", True),
        )
        for field, value in invalid_fields:
            with self.subTest(field=field):
                self.assert_validation_error(self.create_account(**{field: value}), field)
        self.assertFalse(get_user_model().objects.filter(username="marine-analyst").exists())

        profile_id = self.register_member()
        url = reverse("user-detail", args=[profile_id])
        for field, value in (("status", User.UserStatus.INACTIVE), ("is_superuser", True)):
            with self.subTest(field=field):
                response = self.client.patch(url, {field: value}, format="json")
                self.assert_validation_error(response, field)

    def test_changes_hashed_password_and_revokes_previous_refresh(self):
        profile_id = self.register_member()
        member_client = APIClient()
        cookie = settings.AUTH_REFRESH_COOKIE_NAME
        login = self.login(member_client, "marine-analyst", INITIAL_PASSWORD)
        self.assertEqual(login.status_code, 200, login.content.decode())
        old_refresh = member_client.cookies[cookie].value
        url = reverse("user-set-password", args=[profile_id])
        weak_password = self.client.post(url, {"password": "1234"}, format="json")
        self.assert_validation_error(weak_password, "password")

        response = self.client.post(url, {"password": NEW_PASSWORD}, format="json")
        self.assertEqual(response.status_code, 204, response.content.decode())
        self.assertFalse(response.content)
        account = User.objects.get(pk=profile_id).account
        self.assertTrue(account.check_password(NEW_PASSWORD))
        self.assertFalse(account.check_password(INITIAL_PASSWORD))
        self.assertEqual(
            self.login(member_client, "marine-analyst", INITIAL_PASSWORD).status_code, 401
        )
        self.assertEqual(self.login(member_client, "marine-analyst", NEW_PASSWORD).status_code, 200)
        member_client.cookies[cookie] = old_refresh
        self.assertEqual(member_client.post(reverse("auth-refresh")).status_code, 401)

    def test_deactivation_and_reactivation_preserve_owners_and_revoke_refresh(self):
        profile_id = self.register_member()
        profile = User.objects.get(pk=profile_id)
        dataset = Dataset.objects.create(name="Audio de prueba", type="audio", owner=profile)
        version = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="v1",
            storage_uri="s3://biogestor-pruebas/audio/v1/",
            created_by=profile,
        )
        member_client = APIClient()
        login = self.login(member_client, "marine-analyst", INITIAL_PASSWORD)
        self.assertEqual(login.status_code, 200, login.content.decode())
        cookie = settings.AUTH_REFRESH_COOKIE_NAME
        old_refresh = member_client.cookies[cookie].value
        member_client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.json()['access']}")

        deactivated = self.client.post(reverse("user-deactivate", args=[profile_id]))
        self.assertEqual(deactivated.status_code, 200, deactivated.content.decode())
        profile.refresh_from_db()
        self.assertFalse(profile.is_active)
        self.assertFalse(profile.account.is_active)
        self.assertEqual(member_client.get(reverse("auth-me")).status_code, 401)
        self.assertEqual(
            self.login(member_client, "marine-analyst", INITIAL_PASSWORD).status_code, 401
        )

        activated = self.client.post(reverse("user-activate", args=[profile_id]))
        self.assertEqual(activated.status_code, 200, activated.content.decode())
        profile.refresh_from_db()
        self.assertTrue(profile.is_active)
        self.assertTrue(profile.account.is_active)
        member_client.cookies[cookie] = old_refresh
        self.assertEqual(member_client.post(reverse("auth-refresh")).status_code, 401)
        self.assertEqual(
            self.login(member_client, "marine-analyst", INITIAL_PASSWORD).status_code, 200
        )
        dataset.refresh_from_db()
        version.refresh_from_db()
        self.assertEqual(dataset.owner_id, profile_id)
        self.assertEqual(version.created_by_id, profile_id)

    def test_protects_the_last_superuser_with_an_active_platform_profile(self):
        get_user_model().objects.create_superuser(username="root-without-profile", password=None)
        inactive = self.create_profile("inactive-root", role=self.role, superuser=True)
        inactive.status = User.UserStatus.INACTIVE
        inactive.save(update_fields=["status"])
        url = reverse("user-deactivate", args=[self.administrator.pk])

        conflict = self.client.post(url)
        self.assertEqual(conflict.status_code, 409, conflict.content.decode())
        self.administrator.refresh_from_db()
        self.assertTrue(self.administrator.is_active)
        self.assertTrue(self.administrator.account.is_active)

        self.create_profile("backup-root", role=self.role, superuser=True)
        response = self.client.post(url)
        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(self.client.get(self.admin_list_url).status_code, 401)

    def test_linking_a_legacy_profile_keeps_its_id_and_requires_a_password(self):
        profile = User.objects.create(name="Perfil histórico", role=self.role)
        url = reverse("user-detail", args=[profile.pk])
        password_url = reverse("user-set-password", args=[profile.pk])
        self.assertIsNone(self.client.get(url).json()["username"])
        missing_account = self.client.post(
            password_url, {"password": INITIAL_PASSWORD}, format="json"
        )
        self.assertEqual(missing_account.status_code, 409, missing_account.content.decode())

        linked = self.client.patch(url, {"username": "legacy-member"}, format="json")
        self.assertEqual(linked.status_code, 200, linked.content.decode())
        self.assertEqual(linked.json()["id"], profile.pk)
        profile.refresh_from_db()
        self.assertFalse(profile.account.has_usable_password())
        updated = self.client.post(password_url, {"password": INITIAL_PASSWORD}, format="json")
        self.assertEqual(updated.status_code, 204, updated.content.decode())
        self.assertEqual(
            self.login(APIClient(), "legacy-member", INITIAL_PASSWORD).status_code, 200
        )

    def test_audit_records_account_mutations_without_passwords_or_personal_data(self):
        email = "audit-private@example.com"
        new_role = Role.objects.create(code="audit-role", name="Nuevo rol de auditoría")
        with (
            self.assertLogs("apps.users.account_management", level="INFO") as audit,
            self.captureOnCommitCallbacks(execute=True),
        ):
            created = self.create_account(email=email)
            self.assertEqual(created.status_code, 201, created.content.decode())
            profile_id = created.json()["id"]
            edit = self.client.patch(
                reverse("user-detail", args=[profile_id]), {"role": new_role.pk}, format="json"
            )
            password_change = self.client.post(
                reverse("user-set-password", args=[profile_id]),
                {"password": NEW_PASSWORD},
                format="json",
            )
            deactivation = self.client.post(reverse("user-deactivate", args=[profile_id]))

        self.assertEqual(edit.status_code, 200, edit.content.decode())
        self.assertEqual(password_change.status_code, 204, password_change.content.decode())
        self.assertEqual(deactivation.status_code, 200, deactivation.content.decode())
        self.assertCountEqual(
            AuditLog.objects.filter(
                actor=self.administrator,
                resource_type=AuditResource.ACCOUNT,
                resource_id=str(profile_id),
            ).values_list("action", flat=True),
            ["created", "updated", "password_set", "deactivated"],
        )
        self.assertEqual(len(audit.records), 4)
        log = "\n".join(audit.output)
        for action in ("created", "updated", "password_set", "deactivated"):
            with self.subTest(action=action):
                self.assertIn(f"action={action}", log)
        self.assertIn(f"actor_id={self.administrator.account_id}", log)
        self.assertIn(f"profile_id={profile_id}", log)
        for value in (email, INITIAL_PASSWORD, NEW_PASSWORD, "marine-analyst"):
            self.assertNotIn(value, log)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ConcurrentAccountManagementTests(APITransactionTestCase):
    def test_password_reset_revokes_refresh_rotated_concurrently(self):
        role = Role.objects.create(code="session-admin", name="Administración de sesiones")
        administrator = AccountManagementTests.create_profile(
            "session-root", role=role, superuser=True
        )
        member = AccountManagementTests.create_profile("session-member", role=role)
        member.account.set_password(INITIAL_PASSWORD)
        member.account.save(update_fields=["password"])
        member_client = APIClient()
        self.assertEqual(
            AccountManagementTests.login(
                member_client, "session-member", INITIAL_PASSWORD
            ).status_code,
            200,
        )

        rotating = Event()
        release_rotation = Event()
        resetting = Event()
        reset_done = Event()
        original_outstand = RefreshToken.outstand

        def pause_rotation(token):
            rotating.set()
            if not release_rotation.wait(timeout=10):
                raise TimeoutError("Refresh rotation did not resume")
            return original_outstand(token)

        def rotate():
            try:
                return member_client.post(reverse("auth-refresh")).status_code
            finally:
                connections.close_all()

        def reset_password():
            client = APIClient()
            AccountManagementTests.authenticate(client, administrator)
            resetting.set()
            try:
                return client.post(
                    reverse("user-set-password", args=[member.pk]),
                    {"password": NEW_PASSWORD},
                    format="json",
                ).status_code
            finally:
                reset_done.set()
                connections.close_all()

        with (
            patch.object(RefreshToken, "outstand", pause_rotation),
            ThreadPoolExecutor(max_workers=2) as executor,
        ):
            rotation = executor.submit(rotate)
            try:
                self.assertTrue(rotating.wait(timeout=10))
                reset = executor.submit(reset_password)
                self.assertTrue(resetting.wait(timeout=10))
                self.assertFalse(reset_done.wait(timeout=1))
            finally:
                release_rotation.set()
            self.assertEqual(rotation.result(timeout=10), 200)
            self.assertEqual(reset.result(timeout=10), 204)

        self.assertEqual(member_client.post(reverse("auth-refresh")).status_code, 401)

    def test_two_concurrent_deactivations_leave_one_superuser_active(self):
        role = Role.objects.create(code="concurrent-admin", name="Administradores de prueba")
        administrators = [
            AccountManagementTests.create_profile(username, role=role, superuser=True)
            for username in ("concurrent-admin-a", "concurrent-admin-b")
        ]
        ready = Barrier(len(administrators))

        def deactivate(profile):
            client = APIClient()
            try:
                AccountManagementTests.authenticate(client, profile)
                url = reverse("user-deactivate", args=[profile.pk])
                ready.wait(timeout=10)
                return client.post(url).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertCountEqual(executor.map(deactivate, administrators), [200, 409])

        self.assertEqual(
            User.objects.filter(
                account__is_superuser=True,
                account__is_active=True,
                status=User.UserStatus.ACTIVE,
            ).count(),
            1,
        )
