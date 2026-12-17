"""Coverage for the initial role configuration and historical profile migration."""

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models import ProtectedError
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from .models import Permission, Role, User

ADMIN_ROLE = "administrator"


class ConfigurableRoleTests(TestCase):
    def test_seed_contains_one_permission_per_operation_and_preserves_admin_access(self):
        administrator = Role.objects.get(pk=ADMIN_ROLE)
        expected_grants = {
            (resource, operation)
            for resource in ("datasets", "dataset_versions", "models")
            for operation in ("view", "create", "update", "delete")
        } | {
            ("model_versions", "view"),
            ("model_versions", "create"),
            ("model_versions", "delete"),
            ("catalogs", "create_inline"),
        }

        self.assertEqual(administrator.name, "Administrator")
        self.assertTrue(administrator.is_active)
        self.assertEqual(Permission.objects.count(), 25)
        self.assertEqual(
            set(administrator.permissions.values_list("resource", "operation")),
            expected_grants,
        )
        for permission in Permission.objects.all():
            self.assertEqual(permission.code, f"{permission.resource}.{permission.operation}")

    def test_grants_distinguish_resource_operation_and_role_status(self):
        role = Role.objects.create(code="dataset-reader", name="Dataset reader")
        permission = Permission.objects.get(resource="datasets", operation="view")
        role.permissions.add(permission)

        self.assertTrue(role.allows("datasets", "view"))
        self.assertFalse(role.allows("datasets", "create"))
        self.assertFalse(role.allows("models", "view"))

        role.is_active = False
        role.save(update_fields=["is_active"])

        self.assertFalse(role.allows("datasets", "view"))

    def test_database_rejects_a_duplicate_resource_and_operation(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Permission.objects.create(
                code="datasets.view",
                name="Duplicate view permission",
                resource="datasets",
                operation="view",
            )

    def test_database_rejects_a_code_that_disagrees_with_the_resource_and_operation(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Permission.objects.create(
                code="fixtures.read",
                name="Inconsistent fixture permission",
                resource="fixtures",
                operation="view",
            )

    def test_renaming_a_role_keeps_the_profile_and_protects_the_relation(self):
        role = Role.objects.create(code="dataset-reader", name="Dataset reader")
        profile = User.objects.create(name="Reader", email="reader@example.com", role=role)

        role.name = "Read-only access"
        role.save(update_fields=["name"])

        profile.refresh_from_db()
        self.assertEqual(profile.role_id, "dataset-reader")
        self.assertEqual(profile.role.name, "Read-only access")
        with self.assertRaises(ProtectedError):
            role.delete()


class ConfigurableRoleMigrationTests(TransactionTestCase):
    migrate_from = ("users", "0002_user_account")
    migrate_to = ("users", "0004_profile_role")

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def test_upgrade_preserves_historical_access_and_ownership(self):
        latest_targets = MigrationExecutor(connection).loader.graph.leaf_nodes()
        self.addCleanup(self.migrate, latest_targets)
        historical_targets = [
            self.migrate_from if app == "users" else (app, name) for app, name in latest_targets
        ]
        upgraded_targets = [
            self.migrate_to if app == "users" else (app, name) for app, name in latest_targets
        ]
        old_apps = self.migrate(historical_targets)
        old_account = old_apps.get_model("auth", "User")
        old_profile = old_apps.get_model("users", "User")
        old_dataset = old_apps.get_model("datasets", "Dataset")
        old_dataset_version = old_apps.get_model("datasets", "DatasetVersion")
        old_catalog_entry = old_apps.get_model("catalogs", "CatalogEntry")
        old_model = old_apps.get_model("ml_models", "Model")
        old_model_version = old_apps.get_model("ml_models", "ModelVersion")
        old_training_usage = old_apps.get_model("ml_models", "ModelVersionDatasetVersion")

        profiles = []
        historical_privileges = {}
        for username, role_code, is_superuser in (
            ("legacy-admin", ADMIN_ROLE, False),
            ("legacy-superuser", ADMIN_ROLE, True),
            ("legacy-researcher", "legacy-researcher", False),
        ):
            account = old_account.objects.create(
                username=username,
                is_superuser=is_superuser,
                is_staff=is_superuser,
            )
            historical_privileges[account.pk] = (account.is_superuser, account.is_staff)
            profiles.append(
                old_profile.objects.create(
                    name=username,
                    email=f"{username}@example.com",
                    account_id=account.pk,
                    role=role_code,
                )
            )
        administrator, superuser, researcher = profiles
        standalone_superuser = old_account.objects.create(
            username="standalone-superuser", is_superuser=True, is_staff=True
        )
        historical_privileges[standalone_superuser.pk] = (
            standalone_superuser.is_superuser,
            standalone_superuser.is_staff,
        )
        dataset = old_dataset.objects.create(
            name="Historical dataset", type="csv", owner=researcher
        )
        version = old_dataset_version.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="v1.0.0",
            storage_uri="s3://biogestor-pruebas/historical-dataset/v1/",
            created_by=administrator,
        )
        model_type = old_catalog_entry.objects.create(category="model_type", name="Historical type")
        model = old_model.objects.create(
            name="Historical model",
            slug="historical-model",
            owner=superuser,
            type_entry=model_type,
        )
        model_status = old_catalog_entry.objects.create(
            category="model_status", name="Historical status"
        )
        with transaction.atomic():
            model_version = old_model_version.objects.create(
                model=model,
                version_number=1,
                version_label="v1.0.0",
                artifact_uri="s3://biogestor-pruebas/historical-model/v1/",
                status_entry=model_status,
                created_by=researcher,
            )
            old_training_usage.objects.create(
                model_version=model_version, dataset_version=version, usage_type="training"
            )

        new_apps = self.migrate(upgraded_targets)
        new_profile = new_apps.get_model("users", "User")
        new_dataset = new_apps.get_model("datasets", "Dataset")
        new_dataset_version = new_apps.get_model("datasets", "DatasetVersion")
        new_model = new_apps.get_model("ml_models", "Model")
        new_model_version = new_apps.get_model("ml_models", "ModelVersion")

        for historical in profiles:
            with self.subTest(profile=historical.name):
                migrated = new_profile.objects.get(pk=historical.pk)
                self.assertEqual(migrated.account_id, historical.account_id)
                self.assertEqual(migrated.role_id, historical.role)
        self.assertEqual(new_dataset.objects.get(pk=dataset.pk).owner_id, researcher.pk)
        self.assertEqual(
            new_dataset_version.objects.get(pk=version.pk).created_by_id, administrator.pk
        )
        self.assertEqual(new_model.objects.get(pk=model.pk).owner_id, superuser.pk)
        self.assertEqual(
            new_model_version.objects.get(pk=model_version.pk).created_by_id, researcher.pk
        )
        legacy_role = Role.objects.get(pk="legacy-researcher")
        self.assertFalse(legacy_role.is_active)
        self.assertFalse(legacy_role.permissions.exists())

        self.migrate(latest_targets)
        for account_id, expected_status in (
            (administrator.account_id, 200),
            (superuser.account_id, 200),
            (researcher.account_id, 403),
            (standalone_superuser.pk, 401),
        ):
            with self.subTest(account_id=account_id):
                account = get_user_model().objects.get(pk=account_id)
                self.assertEqual(
                    (account.is_superuser, account.is_staff), historical_privileges[account_id]
                )
                token = AccessToken.for_user(account)
                response = APIClient().get(
                    reverse("user-list"), HTTP_AUTHORIZATION=f"Bearer {token}"
                )
                self.assertEqual(response.status_code, expected_status)

        reverted_apps = self.migrate(historical_targets)
        reverted_profile = reverted_apps.get_model("users", "User")
        reverted_dataset = reverted_apps.get_model("datasets", "Dataset")
        self.assertEqual(reverted_profile.objects.get(pk=administrator.pk).role, ADMIN_ROLE)
        self.assertEqual(reverted_profile.objects.get(pk=researcher.pk).role, "legacy-researcher")
        self.assertEqual(reverted_dataset.objects.get(pk=dataset.pk).owner_id, researcher.pk)
