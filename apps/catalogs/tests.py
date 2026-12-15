from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from apps.ml_models.catalog_defaults import ensure_model_catalog, model_type_id
from apps.users.models import Role
from apps.users.testing import AuthenticatedAPITestCase

from .models import CatalogEntry, OrganizationSettings


def create_model_types():
    ensure_model_catalog(CatalogEntry.objects)
    for code in ("classification", "regression", "detection", "segmentation", "tracking"):
        CatalogEntry.objects.get_or_create(
            pk=model_type_id(code),
            defaults={"category": CatalogEntry.Category.MODEL_TYPE, "name": code.title()},
        )


class CatalogEntryModelTests(TestCase):
    def setUp(self):
        create_model_types()

    def test_seeded_model_types_are_active_and_have_stable_ids(self):
        entries = CatalogEntry.objects.filter(
            pk__in=[model_type_id("computational"), model_type_id("statistical")]
        )

        self.assertEqual(entries.count(), 2)
        self.assertEqual(
            set(entries.values_list("name", flat=True)),
            {"Computacional", "Estadístico"},
        )
        self.assertEqual(entries.filter(is_active=True).count(), 2)

    def test_subtype_requires_model_type_parent(self):
        model_type = CatalogEntry.objects.get(name="Classification")
        subtype = CatalogEntry(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Image classification",
            parent=model_type,
        )
        subtype.full_clean()
        subtype.save()

        self.assertEqual(subtype.parent_id, model_type.pk)

        invalid = CatalogEntry(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Invalid",
            parent=None,
        )
        with self.assertRaises(ValidationError):
            invalid.full_clean()

        wrong_parent = CatalogEntry(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Wrong parent",
            parent=CatalogEntry.objects.create(
                category=CatalogEntry.Category.DATASET_TYPE,
                name="Dataset",
            ),
        )
        with self.assertRaises(ValidationError):
            wrong_parent.full_clean()

    def test_type_cannot_have_parent(self):
        model_type = CatalogEntry.objects.get(name="Classification")
        invalid = CatalogEntry(
            category=CatalogEntry.Category.MODEL_TYPE,
            name="Invalid type",
            parent=model_type,
        )

        with self.assertRaises(ValidationError):
            invalid.full_clean()

    def test_uniqueness_is_scoped_by_category_and_parent(self):
        model_type = CatalogEntry.objects.get(name="Classification")
        other_type = CatalogEntry.objects.get(name="Regression")
        CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Shared name",
            parent=model_type,
        )
        CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Shared name",
            parent=other_type,
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            CatalogEntry.objects.create(
                category=CatalogEntry.Category.MODEL_SUBTYPE,
                name="Shared name",
                parent=model_type,
            )


class CatalogEntryApiTests(AuthenticatedAPITestCase):
    def setUp(self):
        super().setUp()
        create_model_types()

    def test_lists_active_model_types_with_stable_ids(self):
        response = self.client.get(reverse("catalog-entry-list", args=["model_type"]))

        self.assertEqual(response.status_code, 200)
        items = response.json()["items"]
        self.assertEqual({item["name"] for item in items}, {"Computacional", "Estadístico"})
        self.assertTrue(all(item["is_active"] for item in items))
        self.assertTrue(all(item["parent_id"] is None for item in items))

    def test_filters_subtypes_by_type_and_inactive_state(self):
        model_type = CatalogEntry.objects.create(category="model_type", name="Neuronal")
        active = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Active subtype",
            parent=model_type,
            is_active=True,
        )
        inactive = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Inactive subtype",
            parent=model_type,
            is_active=False,
        )
        other_type = CatalogEntry.objects.get(name="Estadístico")
        CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Other subtype",
            parent=other_type,
        )

        active_response = self.client.get(
            reverse("catalog-entry-list", args=["model_subtype"]),
            {"type_id": str(model_type.pk)},
        )
        all_response = self.client.get(
            reverse("catalog-entry-list", args=["model_subtype"]),
            {"type_id": str(model_type.pk), "include_inactive": "true"},
        )

        self.assertEqual(active_response.status_code, 200, active_response.content.decode())
        self.assertEqual(all_response.status_code, 200, all_response.content.decode())
        self.assertEqual(
            [item["id"] for item in active_response.json()["items"]],
            [str(active.pk)],
        )
        self.assertEqual(
            {item["id"] for item in all_response.json()["items"]},
            {str(active.pk), str(inactive.pk)},
        )

    def test_rejects_unknown_category_and_invalid_type_filter(self):
        unknown = self.client.get(reverse("catalog-entry-list", args=["unknown"]))
        invalid_uuid = self.client.get(
            reverse("catalog-entry-list", args=["model_subtype"]),
            {"type_id": "not-a-uuid"},
        )

        self.assertEqual(unknown.status_code, 400)
        self.assertEqual(invalid_uuid.status_code, 400)

    def test_requires_authentication(self):
        self.client.credentials()
        self.client.force_authenticate(user=None)

        response = self.client.get(reverse("catalog-entry-list", args=["model_type"]))

        self.assertEqual(response.status_code, 401)

    def test_quick_creation_requires_permission_and_an_active_parent(self):
        types_url = reverse("catalog-entry-list", args=["model_type"])
        subtypes_url = reverse("catalog-entry-list", args=["model_subtype"])
        response = self.client.post(types_url, {"name": "Red neuronal"}, format="json")
        self.assertEqual(response.status_code, 201, response.content.decode())
        parent_id = response.json()["id"]
        self.assertEqual(
            self.client.post(types_url, {"name": "Red neuronal"}, format="json").status_code, 409
        )
        payload = {"name": "Transformer", "parent_id": parent_id}
        self.assertEqual(self.client.post(subtypes_url, payload, format="json").status_code, 201)
        CatalogEntry.objects.filter(pk=parent_id).update(is_active=False)
        payload["name"] = "Otro subtipo"
        self.assertEqual(self.client.post(subtypes_url, payload, format="json").status_code, 422)

        self.profile.role = Role.objects.create(code="data_scientist", name="Ciencia de datos")
        self.profile.save(update_fields=["role"])
        self.assertEqual(
            self.client.post(types_url, {"name": "Sin permiso"}, format="json").status_code, 403
        )
        self.assertFalse(CatalogEntry.objects.filter(name="Sin permiso").exists())


class CatalogEntryPostgresConstraintTests(TransactionTestCase):
    def test_database_enforces_hierarchy(self):
        model_type = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_TYPE,
            name="Tipo para probar jerarquía",
        )
        dataset_type = CatalogEntry.objects.create(
            category=CatalogEntry.Category.DATASET_TYPE,
            name="Dataset",
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            CatalogEntry.objects.create(
                category=CatalogEntry.Category.MODEL_SUBTYPE,
                name="Invalid parent",
                parent=dataset_type,
            )

        with self.assertRaises(IntegrityError), transaction.atomic():
            CatalogEntry.objects.create(
                category=CatalogEntry.Category.MODEL_TYPE,
                name="Invalid type",
                parent=model_type,
            )

        with self.assertRaises(IntegrityError), transaction.atomic():
            CatalogEntry.objects.create(
                category=CatalogEntry.Category.MODEL_SUBTYPE,
                name="Missing parent",
                parent=None,
            )

    def test_database_rejects_reclassifying_a_type_with_an_inactive_subtype(self):
        parent = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_TYPE,
            name="Tipo de prueba",
        )
        child = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Subtipo histórico",
            parent=parent,
            is_active=False,
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            CatalogEntry.objects.filter(pk=parent.pk).update(
                category=CatalogEntry.Category.DATASET_TYPE,
            )

        parent.refresh_from_db()
        child.refresh_from_db()
        self.assertEqual(parent.category, CatalogEntry.Category.MODEL_TYPE)
        self.assertEqual(child.parent_id, parent.pk)
        self.assertFalse(child.is_active)


class CatalogEntryMigrationTests(TransactionTestCase):
    migrate_from = ("catalogs", "0001_initial")
    migrate_to = ("catalogs", "0003_catalog_hierarchy_trigger")

    def restore_latest_migrations(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_migration_creates_stable_model_types_and_hierarchy(self):
        self.addCleanup(self.restore_latest_migrations)
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        old_apps = executor.loader.project_state([self.migrate_from]).apps
        CatalogEntry = old_apps.get_model("catalogs", "CatalogEntry")
        old_seed_names = {"Classification", "Regression", "Detection", "Segmentation", "Tracking"}
        self.assertFalse(CatalogEntry.objects.filter(name__in=old_seed_names).exists())

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        apps = executor.loader.project_state([self.migrate_to]).apps
        CatalogEntry = apps.get_model("catalogs", "CatalogEntry")

        entries = CatalogEntry.objects.filter(category="model_type", name__in=old_seed_names)
        self.assertEqual(entries.count(), 5)
        self.assertEqual(len({entry.pk for entry in entries}), 5)

        model_type = entries.get(name="Classification")
        subtype = CatalogEntry.objects.create(
            category="model_subtype",
            name="Image classification",
            parent_id=model_type.pk,
        )
        self.assertEqual(subtype.parent_id, model_type.pk)

    def test_s4_01_upgrade_preserves_historical_catalog_references(self):
        self.addCleanup(self.restore_latest_migrations)
        model_target = ("ml_models", "0015_model_type_subtype_taxonomy")
        before = [("catalogs", "0005_seed_dataset_labels"), model_target]
        after = [("catalogs", "0008_protect_catalog_hierarchy"), model_target]

        executor = MigrationExecutor(connection)
        executor.migrate(before)
        old_apps = executor.loader.project_state(before).apps
        old_catalog = old_apps.get_model("catalogs", "CatalogEntry")
        old_model = old_apps.get_model("ml_models", "Model")

        parent, _ = old_catalog.objects.get_or_create(
            pk=model_type_id("computational"),
            defaults={"category": "model_type", "name": "Computacional"},
        )
        subtype = old_catalog.objects.create(
            category="model_subtype",
            name="Subtipo histórico de prueba",
            parent_id=parent.pk,
            is_active=False,
        )
        model = old_model.objects.create(
            name="Modelo histórico de prueba",
            slug="modelo-historico-s401",
            type_entry_id=parent.pk,
            subtype_entry_id=subtype.pk,
        )

        ids = [parent.pk, subtype.pk]
        fields = ("id", "category", "name", "parent_id", "is_active")
        expected = list(old_catalog.objects.filter(pk__in=ids).order_by("pk").values(*fields))

        executor = MigrationExecutor(connection)
        executor.migrate(after)
        new_apps = executor.loader.project_state(after).apps
        new_catalog = new_apps.get_model("catalogs", "CatalogEntry")
        new_model = new_apps.get_model("ml_models", "Model")

        actual = list(new_catalog.objects.filter(pk__in=ids).order_by("pk").values(*fields))
        self.assertEqual(actual, expected)

        migrated = new_model.objects.get(pk=model.pk)
        self.assertEqual(migrated.type_entry_id, parent.pk)
        self.assertEqual(migrated.subtype_entry_id, subtype.pk)
        self.assertFalse(migrated.subtype_entry.is_active)


class OrganizationSettingsTests(TestCase):
    def test_migration_initializes_biodynamics(self):
        settings = OrganizationSettings.objects.get(pk=1)
        self.assertEqual(settings.name, "BioDynamics")
        self.assertIsNone(settings.updated_by_id)

    def test_database_rejects_id_other_than_one(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            OrganizationSettings.objects.create(pk=2, name="Otra organización")
