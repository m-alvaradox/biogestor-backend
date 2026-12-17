from datetime import date
from uuid import NAMESPACE_URL, uuid5

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings, tag
from rest_framework.test import APIClient

from apps.catalogs.defaults import DATASET_CATALOG_DEFAULTS, dataset_label_id
from apps.datasets.serializers import DatasetUpdateSerializer
from apps.ml_models.catalog_defaults import model_type_id
from apps.ml_models.models import MODEL_STATUS_IDS
from apps.users.models import User
from apps.users.testing import ensure_administrator_role

from .adp12_fixture import (
    ARTIFACT_URI,
    DATASET_URI,
    LEGACY_TARGET,
    MODEL_ID,
    MODEL_VERSION_ID,
    SNAPSHOT_IDS,
    create_legacy_records,
)


def migrate_to_latest():
    executor = MigrationExecutor(connection)
    catalog_entry_model = executor.loader.project_state(
        [("catalogs", "0003_catalog_hierarchy_trigger")]
    ).apps.get_model("catalogs", "CatalogEntry")
    for index, name in enumerate(
        ("Classification", "Regression", "Detection", "Segmentation", "Tracking"),
        start=1,
    ):
        code = name.lower()
        catalog_entry_model.objects.update_or_create(
            id=uuid5(NAMESPACE_URL, f"biogestor:model_type:{code}"),
            defaults={
                "category": "model_type",
                "name": name,
                "sort_order": index * 10,
            },
        )
    if ("catalogs", "0004_seed_model_statuses") in executor.loader.applied_migrations:
        for code, name in (
            ("experimental", "Experimental"),
            ("evaluation", "En evaluación"),
            ("approved", "Aprobado"),
            ("obsolete", "Obsoleto"),
        ):
            catalog_entry_model.objects.get_or_create(
                pk=MODEL_STATUS_IDS[code], defaults={"category": "model_status", "name": name}
            )
    if ("catalogs", "0005_seed_dataset_labels") in executor.loader.applied_migrations:
        for category, labels in DATASET_CATALOG_DEFAULTS.items():
            for code, name in labels.items():
                catalog_entry_model.objects.get_or_create(
                    pk=dataset_label_id(category, code),
                    defaults={"category": category, "name": name},
                )
    executor.migrate(executor.loader.graph.leaf_nodes())


def prepare_migration_test(test_case):
    test_case.addCleanup(migrate_to_latest)
    ensure_administrator_role()


@tag("migration_executor")
class Adp12UpgradeTests(TransactionTestCase):
    def test_upgrades_legacy_data_and_retains_exact_version_relationships(self):
        prepare_migration_test(self)
        executor = MigrationExecutor(connection)
        targets = [("datasets", "0003_datasetversion"), LEGACY_TARGET]
        executor.migrate(targets)
        apps = executor.loader.project_state(targets).apps
        records = create_legacy_records(apps)

        migrate_to_latest()
        executor = MigrationExecutor(connection)
        current_apps = executor.loader.project_state().apps
        dataset = current_apps.get_model("datasets", "Dataset").objects.get(pk=records.dataset_id)
        self.assertEqual(dataset.owner_id, records.author_id)
        self.assertEqual(dataset.description, "Descripción histórica")
        self.assertEqual(dataset.storage_uri, DATASET_URI)
        self.assertEqual(dataset.file_count, 2)
        self.assertEqual(
            dataset.metadata,
            {
                "species": "Etiqueta anterior",
                "legacy_species": "Tilapia",
                "samples": [1, False, None],
            },
        )
        self.assertEqual(dataset.type_entry.name, "Audio")
        self.assertEqual(dataset.status_entry.name, "Procesando")

        model = current_apps.get_model("ml_models", "Model").objects.get(pk=MODEL_ID)
        self.assertEqual(model.category, "computational")
        self.assertEqual(model.type_entry.name, "Computacional")
        self.assertEqual(model.subtype_entry.name, "Clasificación")
        self.assertIsNone(model.owner_id)
        version = model.versions.get(pk=MODEL_VERSION_ID)
        self.assertEqual(version.version_label, "2.1.0")
        self.assertEqual(version.status_entry_id, MODEL_STATUS_IDS["approved"])
        self.assertEqual(version.artifact_uri, ARTIFACT_URI)
        self.assertEqual(version.checksum, "c" * 64)
        self.assertEqual(version.metrics, {"accuracy": 0.83})
        definition_model = current_apps.get_model("ml_models", "MetricDefinition")
        self.assertFalse(definition_model.objects.filter(model_id=version.model_id).exists())
        self.assertCountEqual(
            version.dataset_usages.values_list("dataset_version_id", "usage_type"),
            [(SNAPSHOT_IDS[0], "training"), (SNAPSHOT_IDS[1], "validation")],
        )
        self.assertEqual(
            list(
                dataset.versions.order_by("version_number").values_list(
                    "id", "version_label", "checksum"
                )
            ),
            [(SNAPSHOT_IDS[0], "v1", "1" * 64), (SNAPSHOT_IDS[1], "v2", "2" * 64)],
        )


@tag("migration_executor")
class ModelTaxonomyMigrationTests(TransactionTestCase):
    def test_migrates_legacy_types_and_preserves_custom_and_unclassified_assignments(self):
        prepare_migration_test(self)
        old_target = [("ml_models", "0013_finalize_modelversion_status")]
        executor = MigrationExecutor(connection)
        executor.migrate(old_target)
        old_apps = executor.loader.project_state(old_target).apps
        CatalogEntry = old_apps.get_model("catalogs", "CatalogEntry")
        Model = old_apps.get_model("ml_models", "Model")
        legacy_type, _ = CatalogEntry.objects.get_or_create(
            pk=model_type_id("detection"),
            defaults={"category": "model_type", "name": "Detection"},
        )
        custom_subtype = CatalogEntry.objects.create(
            category="model_subtype", parent=legacy_type, name="Detección acústica", is_active=False
        )
        assigned = Model.objects.create(
            slug="assigned",
            name="Asignado",
            category="statistical",
            type="detection",
            type_entry=legacy_type,
            subtype_entry=custom_subtype,
        )
        unknown = Model.objects.create(
            slug="unknown", name="Sin categoría", type="detection", type_entry=legacy_type
        )
        custom_type = CatalogEntry.objects.create(category="model_type", name="Neuronal")
        custom = Model.objects.create(
            slug="custom", name="Personalizado", category="computational", type_entry=custom_type
        )

        new_target = [("ml_models", "0015_model_type_subtype_taxonomy")]
        executor = MigrationExecutor(connection)
        executor.migrate(new_target)
        new_apps = executor.loader.project_state(new_target).apps
        Model = new_apps.get_model("ml_models", "Model")
        history = Model.objects.get(pk=assigned.pk)
        self.assertEqual(history.category, "statistical")
        self.assertEqual(history.type_entry.name, "Estadístico")
        self.assertEqual(history.subtype_entry.name, custom_subtype.name)
        self.assertFalse(history.subtype_entry.is_active)
        self.assertEqual(history.subtype_entry.parent_id, history.type_entry_id)
        self.assertEqual(history.legacy_catalog_assignment["subtype_id"], str(custom_subtype.pk))
        fallback = Model.objects.get(pk=unknown.pk)
        self.assertEqual(fallback.type_entry.name, "Sin tipo histórico")
        self.assertFalse(fallback.type_entry.is_active)
        self.assertEqual(fallback.subtype_entry.name, "Detección")
        self.assertEqual(Model.objects.get(pk=custom.pk).type_entry_id, custom_type.pk)


@tag("migration_executor")
class DatasetHistoricalMetadataMigrationTests(TransactionTestCase):
    migrate_from = ("datasets", "0003_datasetversion")
    migrate_to = ("datasets", "0005_migrate_dataset_historical_metadata")

    def setUp(self):
        super().setUp()
        prepare_migration_test(self)
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        old_apps = executor.loader.project_state([self.migrate_from]).apps

        Dataset = old_apps.get_model("datasets", "Dataset")
        Dataset.objects.create(
            name="Sin metadatos",
            type="text",
            type_metadata=None,
        )
        Dataset.objects.create(
            name="Metadatos históricos",
            type="audio",
            description="Descripción histórica",
            species="Penaeus vannamei",
            farm="Granja Norte",
            pool="P-3",
            capture_date=date(2024, 10, 12),
            license="CC-BY-4.0",
            type_metadata={
                "count": 12,
                "enabled": True,
                "samples": [1, None, {"depth": 3.5}],
                "nullable": None,
                "nested": {"valid": False},
            },
            s3_uri="s3://biogestor-data/audio/historical/",
            file_format=".WAV",
            size_bytes=4700000,
            file_count=12,
        )
        Dataset.objects.create(
            name="Colisión de claves",
            type="csv",
            species="Valor histórico",
            type_metadata={
                "species": "Valor de type_metadata",
                "legacy_species": "Otro valor existente",
            },
        )
        Dataset.objects.create(
            name="type_metadata no objeto",
            type="other",
            type_metadata=["uno", None, {"dos": 2}],
        )

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        self.apps = executor.loader.project_state([self.migrate_to]).apps

    def test_migrates_empty_and_varied_historical_metadata(self):
        Dataset = self.apps.get_model("datasets", "Dataset")

        empty = Dataset.objects.get(name="Sin metadatos")
        varied = Dataset.objects.get(name="Metadatos históricos")

        self.assertEqual(empty.metadata, {})
        self.assertEqual(
            varied.metadata,
            {
                "count": 12,
                "enabled": True,
                "samples": [1, None, {"depth": 3.5}],
                "nullable": None,
                "nested": {"valid": False},
                "species": "Penaeus vannamei",
                "farm": "Granja Norte",
                "pool": "P-3",
                "capture_date": "2024-10-12",
                "license": "CC-BY-4.0",
            },
        )

    def test_preserves_collisions_and_non_object_type_metadata(self):
        Dataset = self.apps.get_model("datasets", "Dataset")

        collision = Dataset.objects.get(name="Colisión de claves")
        non_object = Dataset.objects.get(name="type_metadata no objeto")

        self.assertEqual(
            collision.metadata,
            {
                "species": "Valor de type_metadata",
                "legacy_species": "Otro valor existente",
                "legacy_species_2": "Valor histórico",
            },
        )
        self.assertEqual(
            non_object.metadata,
            {"type_metadata": ["uno", None, {"dos": 2}]},
        )

    def test_preserves_adp_01_fields_and_storage(self):
        Dataset = self.apps.get_model("datasets", "Dataset")

        dataset = Dataset.objects.get(name="Metadatos históricos")

        self.assertEqual(dataset.type, "audio")
        self.assertEqual(dataset.status, "active")
        self.assertIsNone(dataset.owner_id)
        self.assertEqual(dataset.description, "Descripción histórica")
        self.assertEqual(dataset.s3_uri, "s3://biogestor-data/audio/historical/")
        self.assertEqual(dataset.file_format, ".WAV")
        self.assertEqual(dataset.size_bytes, 4700000)
        self.assertEqual(dataset.file_count, 12)


@tag("migration_executor")
class DatasetMetadataRepairMigrationTests(TransactionTestCase):
    migrate_from = ("datasets", "0005_migrate_dataset_historical_metadata")
    migrate_to = ("datasets", "0006_repair_dataset_metadata_keys")

    def setUp(self):
        super().setUp()
        prepare_migration_test(self)
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        old_apps = executor.loader.project_state([self.migrate_from]).apps
        Dataset = old_apps.get_model("datasets", "Dataset")

        Dataset.objects.create(
            name="Metadatos inválidos",
            type="audio",
            metadata={
                "": "raíz",
                "metadata_key": "reservada",
                "metadata_key_2": "también reservada",
                "nested": {
                    "   ": ["lista", {"": False, "valid": None}],
                    "valid": {"count": 12, "enabled": True},
                },
                "items": [{"": 3.5}, {"  ": {"nullable": None}}],
            },
        )

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        self.apps = executor.loader.project_state([self.migrate_to]).apps

    def test_repairs_invalid_keys_without_losing_values_or_types(self):
        Dataset = self.apps.get_model("datasets", "Dataset")
        dataset = Dataset.objects.get(name="Metadatos inválidos")

        self.assertEqual(
            dataset.metadata,
            {
                "metadata_key": "reservada",
                "metadata_key_2": "también reservada",
                "metadata_key_3": "raíz",
                "nested": {
                    "metadata_key": ["lista", {"metadata_key": False, "valid": None}],
                    "valid": {"count": 12, "enabled": True},
                },
                "items": [
                    {"metadata_key": 3.5},
                    {"metadata_key": {"nullable": None}},
                ],
            },
        )

    def test_patch_name_after_repair_preserves_metadata(self):
        Dataset = self.apps.get_model("datasets", "Dataset")
        dataset = Dataset.objects.get(name="Metadatos inválidos")
        expected_metadata = dataset.metadata

        serializer = DatasetUpdateSerializer(
            instance=Dataset.objects.get(pk=dataset.pk),
            data={"name": "Metadatos reparados"},
            partial=True,
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()

        dataset.refresh_from_db()
        self.assertEqual(dataset.name, "Metadatos reparados")
        self.assertEqual(dataset.metadata, expected_metadata)


@tag("migration_executor")
class DatasetStorageUriMigrationTests(TransactionTestCase):
    migrate_from = ("datasets", "0006_repair_dataset_metadata_keys")
    migrate_to = ("datasets", "0009_dataset_s3_uri_unique_for_s3")

    def setUp(self):
        super().setUp()
        prepare_migration_test(self)
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        old_apps = executor.loader.project_state([self.migrate_from]).apps
        Dataset = old_apps.get_model("datasets", "Dataset")

        self.s3_dataset = Dataset.objects.create(
            name="Referencia S3",
            type="audio",
            description="Descripción",
            metadata={"count": 12, "valid": True},
            s3_uri="s3://biogestor-data/audio/prefix/",
            file_format=".WAV",
            size_bytes=4700000,
            file_count=12,
        )
        self.empty_dataset = Dataset.objects.create(
            name="Sin referencia",
            type="text",
            s3_uri="",
            metadata={"empty": None},
        )

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        self.apps = executor.loader.project_state([self.migrate_to]).apps

    def test_copies_references_and_preserves_adp_01_and_adp_02_data(self):
        Dataset = self.apps.get_model("datasets", "Dataset")

        s3_dataset = Dataset.objects.get(pk=self.s3_dataset.pk)
        empty_dataset = Dataset.objects.get(pk=self.empty_dataset.pk)

        self.assertEqual(s3_dataset.storage_uri, "s3://biogestor-data/audio/prefix/")
        self.assertEqual(s3_dataset.s3_uri, "s3://biogestor-data/audio/prefix/")
        self.assertEqual(s3_dataset.description, "Descripción")
        self.assertEqual(s3_dataset.metadata, {"count": 12, "valid": True})
        self.assertEqual(s3_dataset.file_format, ".WAV")
        self.assertEqual(s3_dataset.size_bytes, 4700000)
        self.assertEqual(s3_dataset.file_count, 12)
        self.assertEqual(empty_dataset.storage_uri, "")
        self.assertEqual(empty_dataset.metadata, {"empty": None})

    def test_https_references_do_not_use_s3_uniqueness(self):
        Dataset = self.apps.get_model("datasets", "Dataset")
        Dataset.objects.create(
            name="HTTPS uno",
            type="other",
            storage_uri="https://example.com/dataset",
            s3_uri="https://example.com/dataset",
        )
        Dataset.objects.create(
            name="HTTPS dos",
            type="other",
            storage_uri="https://example.com/dataset",
            s3_uri="https://example.com/dataset",
        )

        self.assertEqual(
            Dataset.objects.filter(storage_uri="https://example.com/dataset").count(),
            2,
        )


@override_settings(DEBUG=True)
@tag("migration_executor")
class DatasetS3UriLengthMigrationTests(TransactionTestCase):
    migrate_from = ("datasets", "0009_dataset_s3_uri_unique_for_s3")
    migrate_to = ("datasets", "0010_alter_dataset_s3_uri")

    def setUp(self):
        super().setUp()
        prepare_migration_test(self)
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        old_apps = executor.loader.project_state([self.migrate_from]).apps
        Dataset = old_apps.get_model("datasets", "Dataset")

        self.dataset = Dataset.objects.create(
            name="Referencia histórica inválida",
            type="other",
            storage_uri="http://legacy.example/data",
            s3_uri="http://legacy.example/data",
            metadata={"preserved": True},
            file_format=".CSV",
            size_bytes=1500,
            file_count=8,
        )

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        self.apps = executor.loader.project_state([self.migrate_to]).apps
        account = get_user_model().objects.create_user(username="migration-api-tester")
        User.objects.create(
            name="Migration API Tester",
            email="migration-api-tester@example.com",
            account=account,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=account)

    def test_patch_omitting_reference_preserves_historical_values(self):
        Dataset = self.apps.get_model("datasets", "Dataset")
        dataset = Dataset.objects.get(pk=self.dataset.pk)
        expected_reference = dataset.storage_uri
        migrate_to_latest()

        response = self.client.patch(
            f"/api/v1/datasets/{dataset.pk}/",
            {"name": "Nombre actualizado", "metadata": {"preserved": False}},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(response.json()["type_id"], str(dataset_label_id("dataset_type", "other")))
        self.assertEqual(
            response.json()["status_id"], str(dataset_label_id("dataset_status", "active"))
        )

        dataset.refresh_from_db()
        self.assertEqual(dataset.name, "Nombre actualizado")
        self.assertEqual(dataset.storage_uri, expected_reference)
        self.assertEqual(dataset.s3_uri, expected_reference)
        self.assertEqual(dataset.metadata, {"preserved": False})
        self.assertEqual(dataset.file_format, ".CSV")
        self.assertEqual(dataset.size_bytes, 1500)
        self.assertEqual(dataset.file_count, 8)


@tag("migration_executor")
class DatasetVersionLabelMigrationTests(TransactionTestCase):
    migrate_from = ("datasets", "0011_datasetversion_version_label")
    migrate_to = ("datasets", "0013_datasetversion_label_constraints")

    def setUp(self):
        super().setUp()
        prepare_migration_test(self)
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        old_apps = executor.loader.project_state([self.migrate_from]).apps
        Dataset = old_apps.get_model("datasets", "Dataset")
        DatasetVersion = old_apps.get_model("datasets", "DatasetVersion")
        User = old_apps.get_model("users", "User")

        author = User.objects.create(name="Autor", email="label-author@example.com")
        dataset = Dataset.objects.create(name="Versiones", type="audio", metadata={})
        other_dataset = Dataset.objects.create(name="Otras versiones", type="audio")
        self.dataset_id = dataset.pk
        self.other_dataset_id = other_dataset.pk
        self.reference_ids = {}

        for number, label in (
            (1, "revision"),
            (2, "v3"),
            (3, None),
            (4, "revision"),
            (5, "revision"),
            (6, "x" * 100),
            (7, "x" * 100),
            (8, f"{'x' * 98}_2"),
            (9, None),
        ):
            version = DatasetVersion.objects.create(
                dataset=dataset,
                version_number=number,
                version_label=label,
                storage_uri=f"s3://biogestor-data/dataset/v{number}/manifest.json",
                checksum=f"{number}" * 64,
                metadata={"number": number},
                created_by=author,
            )
            self.reference_ids[number] = version.pk

        DatasetVersion.objects.create(
            dataset=other_dataset,
            version_number=1,
            version_label="v1",
            storage_uri="s3://biogestor-data/other/v1/manifest.json",
            checksum="a" * 64,
            created_by=author,
        )

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        self.apps = executor.loader.project_state([self.migrate_to]).apps

    def test_migrates_labels_and_preserves_version_data(self):
        DatasetVersion = self.apps.get_model("datasets", "DatasetVersion")
        labels = dict(
            DatasetVersion.objects.filter(dataset_id=self.dataset_id)
            .order_by("version_number")
            .values_list("version_number", "version_label")
        )

        self.assertEqual(
            labels,
            {
                1: "revision",
                2: "v3",
                3: "v3_2",
                4: "revision_2",
                5: "revision_3",
                6: "x" * 100,
                7: f"{'x' * 98}_3",
                8: f"{'x' * 98}_2",
                9: "v9",
            },
        )
        self.assertEqual(
            DatasetVersion.objects.get(dataset_id=self.other_dataset_id).version_label,
            "v1",
        )
        migrated_labels = list(
            DatasetVersion.objects.filter(dataset_id=self.dataset_id).values_list(
                "version_label", flat=True
            )
        )
        self.assertEqual(len(migrated_labels), len(set(migrated_labels)))
        self.assertTrue(all(len(label) <= 100 for label in migrated_labels))

        for number, version_id in self.reference_ids.items():
            version = DatasetVersion.objects.get(pk=version_id)
            self.assertEqual(version.version_number, number)
            self.assertEqual(
                version.storage_uri,
                f"s3://biogestor-data/dataset/v{number}/manifest.json",
            )
            self.assertEqual(version.checksum, f"{number}" * 64)
            self.assertEqual(version.metadata, {"number": number})


@tag("migration_executor")
class ModelVersionLabelMigrationTests(TransactionTestCase):
    migrate_from = ("ml_models", "0003_modelversion_text_labels")
    migrate_to = ("ml_models", "0005_modelversion_label_constraints")

    def setUp(self):
        super().setUp()
        prepare_migration_test(self)
        executor = MigrationExecutor(connection)
        migrate_from = [("datasets", "0011_datasetversion_version_label"), self.migrate_from]
        executor.migrate(migrate_from)
        old_apps = executor.loader.project_state(migrate_from).apps
        Dataset = old_apps.get_model("datasets", "Dataset")
        DatasetVersion = old_apps.get_model("datasets", "DatasetVersion")
        Model = old_apps.get_model("ml_models", "Model")
        ModelVersion = old_apps.get_model("ml_models", "ModelVersion")
        ModelVersionDatasetVersion = old_apps.get_model("ml_models", "ModelVersionDatasetVersion")
        User = old_apps.get_model("users", "User")

        author = User.objects.create(name="Autor", email="model-label-author@example.com")
        dataset = Dataset.objects.create(name="Dataset", type="audio", metadata={})
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="dataset-v1",
            storage_uri="s3://biogestor-data/dataset/v1/manifest.json",
            checksum="a" * 64,
            created_by=author,
        )
        model = Model.objects.create(
            slug="modelo",
            name="Modelo",
            type="classification",
        )
        other_model = Model.objects.create(
            slug="otro-modelo",
            name="Otro modelo",
            type="classification",
        )
        self.model_id = model.pk
        self.other_model_id = other_model.pk
        self.reference_ids = {}

        for number, label in (
            (1, "1.0.0"),
            (2, "1.0.0"),
            (3, None),
            (4, "v3"),
            (5, "y" * 100),
            (6, "y" * 100),
            (7, f"{'y' * 98}_2"),
            (8, None),
        ):
            with transaction.atomic():
                version = ModelVersion.objects.create(
                    model=model,
                    version_number=number,
                    version_label=label,
                    artifact_uri=f"https://example.org/model/v{number}",
                    checksum=f"{number}" * 64,
                    created_by=author,
                )
                ModelVersionDatasetVersion.objects.create(
                    model_version=version,
                    dataset_version=snapshot,
                    usage_type="training",
                )
            self.reference_ids[number] = version.pk

        with transaction.atomic():
            other_version = ModelVersion.objects.create(
                model=other_model,
                version_number=1,
                version_label="1.0.0",
                artifact_uri="https://example.org/other-model",
                checksum="b" * 64,
                created_by=author,
            )
            ModelVersionDatasetVersion.objects.create(
                model_version=other_version,
                dataset_version=snapshot,
                usage_type="training",
            )

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        self.apps = executor.loader.project_state([self.migrate_to]).apps

    def test_migrates_labels_and_preserves_links_and_data(self):
        ModelVersion = self.apps.get_model("ml_models", "ModelVersion")
        ModelVersionDatasetVersion = self.apps.get_model("ml_models", "ModelVersionDatasetVersion")
        labels = dict(
            ModelVersion.objects.filter(model_id=self.model_id)
            .order_by("version_number")
            .values_list("version_number", "version_label")
        )

        self.assertEqual(
            labels,
            {
                1: "1.0.0",
                2: "1.0.0_2",
                3: "v3_2",
                4: "v3",
                5: "y" * 100,
                6: f"{'y' * 98}_3",
                7: f"{'y' * 98}_2",
                8: "v8",
            },
        )
        self.assertEqual(
            ModelVersion.objects.get(model_id=self.other_model_id).version_label,
            "1.0.0",
        )

        for number, version_id in self.reference_ids.items():
            version = ModelVersion.objects.get(pk=version_id)
            self.assertEqual(version.version_number, number)
            self.assertEqual(
                version.artifact_uri,
                f"https://example.org/model/v{number}",
            )
            self.assertEqual(version.checksum, f"{number}" * 64)

        self.assertEqual(
            ModelVersionDatasetVersion.objects.filter(
                model_version_id=self.reference_ids[1],
                usage_type="training",
            ).count(),
            1,
        )
        migrated_labels = list(
            ModelVersion.objects.filter(model_id=self.model_id).values_list(
                "version_label", flat=True
            )
        )
        self.assertEqual(len(migrated_labels), len(set(migrated_labels)))
        self.assertTrue(all(len(label) <= 100 for label in migrated_labels))


@tag("migration_executor")
class DatasetVersionChecksumMigrationTests(TransactionTestCase):
    migrate_from = ("datasets", "0013_datasetversion_label_constraints")
    migrate_to = ("datasets", "0014_optional_datasetversion_checksum")

    def setUp(self):
        super().setUp()
        prepare_migration_test(self)
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        old_apps = executor.loader.project_state([self.migrate_from]).apps
        Dataset = old_apps.get_model("datasets", "Dataset")
        DatasetVersion = old_apps.get_model("datasets", "DatasetVersion")
        User = old_apps.get_model("users", "User")

        author = User.objects.create(name="Autor", email="checksum-author@example.com")
        dataset = Dataset.objects.create(name="Versiones", type="audio")
        self.version = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="revision-1",
            storage_uri="https://example.org/dataset/v1",
            checksum="a" * 64,
            created_by=author,
        )

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        self.apps = executor.loader.project_state([self.migrate_to]).apps

    def test_preserves_checksum_and_allows_null_but_rejects_invalid_value(self):
        DatasetVersion = self.apps.get_model("datasets", "DatasetVersion")
        version = DatasetVersion.objects.get(pk=self.version.pk)

        self.assertEqual(version.checksum, "a" * 64)
        DatasetVersion.objects.filter(pk=version.pk).update(checksum=None)
        version.refresh_from_db()
        self.assertIsNone(version.checksum)

        with self.assertRaises(IntegrityError), transaction.atomic():
            DatasetVersion.objects.filter(pk=version.pk).update(checksum="A" * 64)


@tag("migration_executor")
class ModelVersionChecksumMigrationTests(TransactionTestCase):
    migrate_from = ("ml_models", "0005_modelversion_label_constraints")
    migrate_to = ("ml_models", "0006_optional_modelversion_checksum")

    def setUp(self):
        super().setUp()
        prepare_migration_test(self)
        executor = MigrationExecutor(connection)
        migrate_from = [("datasets", "0013_datasetversion_label_constraints"), self.migrate_from]
        executor.migrate(migrate_from)
        old_apps = executor.loader.project_state(migrate_from).apps
        Dataset = old_apps.get_model("datasets", "Dataset")
        DatasetVersion = old_apps.get_model("datasets", "DatasetVersion")
        Model = old_apps.get_model("ml_models", "Model")
        ModelVersion = old_apps.get_model("ml_models", "ModelVersion")
        ModelVersionDatasetVersion = old_apps.get_model("ml_models", "ModelVersionDatasetVersion")
        User = old_apps.get_model("users", "User")

        author = User.objects.create(name="Autor", email="model-checksum-author@example.com")
        dataset = Dataset.objects.create(name="Dataset", type="audio", metadata={})
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="dataset-v1",
            storage_uri="https://example.org/dataset/v1",
            checksum="a" * 64,
            created_by=author,
        )
        model = Model.objects.create(
            slug="modelo",
            name="Modelo",
            type="classification",
        )
        with transaction.atomic():
            self.version = ModelVersion.objects.create(
                model=model,
                version_number=1,
                version_label="revision-1",
                artifact_uri="https://example.org/model/v1",
                checksum="b" * 64,
                created_by=author,
            )
            ModelVersionDatasetVersion.objects.create(
                model_version=self.version,
                dataset_version=snapshot,
                usage_type="training",
            )

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        self.apps = executor.loader.project_state([self.migrate_to]).apps

    def test_preserves_checksum_and_allows_null_but_rejects_invalid_value(self):
        ModelVersion = self.apps.get_model("ml_models", "ModelVersion")
        ModelVersionDatasetVersion = self.apps.get_model("ml_models", "ModelVersionDatasetVersion")
        version = ModelVersion.objects.get(pk=self.version.pk)

        self.assertEqual(version.checksum, "b" * 64)
        self.assertEqual(
            ModelVersionDatasetVersion.objects.filter(
                model_version_id=version.pk,
                usage_type="training",
            ).count(),
            1,
        )
        ModelVersion.objects.filter(pk=version.pk).update(checksum=None)
        version.refresh_from_db()
        self.assertIsNone(version.checksum)

        with self.assertRaises(IntegrityError), transaction.atomic():
            ModelVersion.objects.filter(pk=version.pk).update(checksum="A" * 64)


@tag("migration_executor")
class ModelCatalogMigrationTests(TransactionTestCase):
    migrate_from = ("ml_models", "0006_optional_modelversion_checksum")
    migrate_to = ("ml_models", "0013_finalize_modelversion_status")

    def setUp(self):
        super().setUp()
        prepare_migration_test(self)
        executor = MigrationExecutor(connection)
        migrate_from = [
            ("catalogs", "0003_catalog_hierarchy_trigger"),
            ("datasets", "0003_datasetversion"),
            self.migrate_from,
        ]
        executor.migrate(migrate_from)
        old_apps = executor.loader.project_state(migrate_from).apps
        CatalogEntry = old_apps.get_model("catalogs", "CatalogEntry")
        Model = old_apps.get_model("ml_models", "Model")
        ModelVersion = old_apps.get_model("ml_models", "ModelVersion")
        Dataset = old_apps.get_model("datasets", "Dataset")
        DatasetVersion = old_apps.get_model("datasets", "DatasetVersion")
        User = old_apps.get_model("users", "User")

        for index, name in enumerate(
            ("Classification", "Regression", "Detection", "Segmentation", "Tracking"),
            start=1,
        ):
            code = name.lower()
            CatalogEntry.objects.update_or_create(
                id=uuid5(NAMESPACE_URL, f"biogestor:model_type:{code}"),
                defaults={
                    "category": "model_type",
                    "name": name,
                    "sort_order": index * 10,
                },
            )

        author = User.objects.create(name="Autor", email="catalog-migration@example.com")
        dataset = Dataset.objects.create(name="Dataset", type="audio")
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            storage_uri="https://example.org/dataset/v1",
            checksum="a" * 64,
            created_by=author,
        )
        self.model_ids = {}
        for code in ("classification", "regression", "detection", "segmentation", "tracking"):
            model = Model.objects.create(
                slug=f"model-{code}",
                name=f"Model {code}",
                type=code,
                category="statistical",
                owner=None,
            )
            with transaction.atomic():
                version = ModelVersion.objects.create(
                    model=model,
                    version_number=1,
                    version_label=f"{code}-v1",
                    status="approved",
                    artifact_uri=f"https://example.org/model/{code}",
                    checksum="b" * 64,
                    created_by=author,
                )
                old_apps.get_model("ml_models", "ModelVersionDatasetVersion").objects.create(
                    model_version=version,
                    dataset_version=snapshot,
                    usage_type="training",
                )
            self.model_ids[code] = model.pk

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        self.apps = executor.loader.project_state([self.migrate_to]).apps

    def test_migrates_types_and_preserves_historical_data(self):
        Model = self.apps.get_model("ml_models", "Model")
        ModelVersion = self.apps.get_model("ml_models", "ModelVersion")
        ModelVersionDatasetVersion = self.apps.get_model("ml_models", "ModelVersionDatasetVersion")

        for code, model_id in self.model_ids.items():
            model = Model.objects.get(pk=model_id)
            expected_id = uuid5(NAMESPACE_URL, f"biogestor:model_type:{code}")
            self.assertEqual(model.type_entry_id, expected_id)
            self.assertIsNone(model.subtype_entry_id)
            self.assertEqual(model.type, code)
            self.assertEqual(model.category, "statistical")
            self.assertIsNone(model.owner_id)
            self.assertEqual(model.slug, f"model-{code}")
            version = ModelVersion.objects.get(model_id=model_id)
            self.assertEqual(version.status, "approved")
            self.assertEqual(version.status_entry_id, MODEL_STATUS_IDS["approved"])

        self.assertEqual(
            ModelVersionDatasetVersion.objects.filter(
                model_version__model_id__in=self.model_ids.values(),
                usage_type="training",
            ).count(),
            5,
        )
        self.assertEqual(ModelVersion.objects.count(), 5)
