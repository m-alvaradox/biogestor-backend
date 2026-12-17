from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class AccountProfileMigrationTests(TransactionTestCase):
    migrate_from = ("users", "0004_profile_role")
    migrate_to = ("users", "0005_account_profile_fields")

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def test_upgrade_links_only_unambiguous_departments_and_preserves_references(self):
        latest_targets = MigrationExecutor(connection).loader.graph.leaf_nodes()
        self.addCleanup(self.migrate, latest_targets)
        other_targets = [target for target in latest_targets if target[0] != "users"]
        old_targets = [*other_targets, self.migrate_from]
        new_targets = [*other_targets, self.migrate_to]

        old_apps = self.migrate(old_targets)
        old_profiles = old_apps.get_model("users", "User").objects
        old_roles = old_apps.get_model("users", "Role").objects
        old_accounts = old_apps.get_model("auth", "User").objects
        old_catalogs = old_apps.get_model("catalogs", "CatalogEntry").objects
        old_datasets = old_apps.get_model("datasets", "Dataset").objects

        old_roles.get_or_create(code="administrator", defaults={"name": "Administrator"})
        archived_department = old_catalogs.create(
            category="department", name="Ciencias", is_active=False
        )
        old_catalogs.create(category="metric_unit", name="Ciencias")
        for name in ("Calidad", "CALIDAD"):
            old_catalogs.create(category="department", name=name)

        linked_account = old_accounts.create(username="account-profile-legacy", is_active=True)
        linked_profile = old_profiles.create(
            name="Responsable histórico",
            email="legacy@example.com",
            dept=" ciencias ",
            account_id=linked_account.pk,
        )
        dataset = old_datasets.create(
            name="Dataset histórico S4-09", type="csv", owner_id=linked_profile.pk
        )
        unlinked_profiles = [
            old_profiles.create(name=label, email=f"historical-{index}@example.com", dept=label)
            for index, label in enumerate(("calidad", "Pendiente"), start=1)
        ]

        new_apps = self.migrate(new_targets)
        new_profiles = new_apps.get_model("users", "User").objects
        new_datasets = new_apps.get_model("datasets", "Dataset").objects

        migrated = new_profiles.get(pk=linked_profile.pk)
        self.assertEqual(migrated.account_id, linked_account.pk)
        self.assertEqual(migrated.email, linked_profile.email)
        self.assertEqual(migrated.dept, linked_profile.dept)
        self.assertEqual(migrated.department_id, archived_department.pk)
        self.assertEqual(new_datasets.get(pk=dataset.pk).owner_id, migrated.pk)
        for profile in unlinked_profiles:
            with self.subTest(dept=profile.dept):
                migrated = new_profiles.get(pk=profile.pk)
                self.assertEqual(migrated.dept, profile.dept)
                self.assertIsNone(migrated.department_id)

        rolled_back = self.migrate(old_targets)
        restored = rolled_back.get_model("users", "User").objects.get(pk=linked_profile.pk)
        self.assertEqual(restored.dept, linked_profile.dept)
        self.assertEqual(restored.account_id, linked_account.pk)
