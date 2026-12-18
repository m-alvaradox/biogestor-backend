from importlib import import_module
from types import SimpleNamespace
from uuid import NAMESPACE_URL, UUID, uuid5

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, tag

from .models import CatalogEntry


class CleanCatalogSeedTests(TestCase):
    def test_initial_labels_exist_with_stable_uuids(self):
        for category, code, name in (
            ("metric_unit", "km", "km"),
            ("department", "research", "Investigación"),
        ):
            with self.subTest(category=category):
                label = CatalogEntry.objects.get(category=category, parent_id=None, name=name)
                self.assertEqual(label.pk, uuid5(NAMESPACE_URL, f"biogestor:{category}:{code}"))
                self.assertTrue(label.is_active)


@tag("migration_executor")
class InitialCatalogLabelsTests(TransactionTestCase):
    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def test_upgrade_and_repeated_seed_preserve_existing_department_and_reference(self):
        latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
        self.addCleanup(self.migrate, latest)
        before = [target for target in latest if target[0] != "catalogs"]
        before.append(("catalogs", "0008_protect_catalog_hierarchy"))
        old_apps = self.migrate(before)
        old_catalog = old_apps.get_model("catalogs", "CatalogEntry")
        old_profiles = old_apps.get_model("users", "User")
        role, _ = old_apps.get_model("users", "Role").objects.get_or_create(
            code="administrator", defaults={"name": "Administrator"}
        )
        old_catalog.objects.filter(category__in=["department", "metric_unit"]).delete()
        department = old_catalog.objects.create(
            id=UUID("b743ea17-b6d4-4660-ac91-66119e24903e"),
            category="department",
            name="Investigación",
            is_active=False,
            sort_order=42,
        )
        profile = old_profiles.objects.create(
            name="Perfil histórico", role=role, department_id=department.pk
        )

        current = self.migrate(latest)
        entries = current.get_model("catalogs", "CatalogEntry").objects
        fields = ("id", "category", "name", "parent_id", "is_active", "sort_order")
        expected = list(entries.order_by("pk").values_list(*fields))
        seed = import_module("apps.catalogs.migrations.0009_seed_units_and_departments").seed_labels
        for _ in range(2):
            seed(current, SimpleNamespace(connection=connection))
            self.assertEqual(list(entries.order_by("pk").values_list(*fields)), expected)

        unit = entries.get(category="metric_unit", name="km")
        self.assertEqual(unit.pk, uuid5(NAMESPACE_URL, "biogestor:metric_unit:km"))
        historical = entries.get(category="department", name="Investigación")
        self.assertEqual(historical.pk, department.pk)
        self.assertFalse(historical.is_active)
        self.assertEqual(historical.sort_order, 42)
        migrated = current.get_model("users", "User").objects.get(pk=profile.pk)
        self.assertEqual(migrated.department_id, department.pk)
