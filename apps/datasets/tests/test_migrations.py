from datetime import date

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings
from rest_framework.test import APIClient

from apps.datasets.serializers import DatasetUpdateSerializer
from apps.users.models import User


class DatasetHistoricalMetadataMigrationTests(TransactionTestCase):
    migrate_from = ("datasets", "0003_datasetversion")
    migrate_to = ("datasets", "0005_migrate_dataset_historical_metadata")

    def setUp(self):
        super().setUp()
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

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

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


class DatasetMetadataRepairMigrationTests(TransactionTestCase):
    migrate_from = ("datasets", "0005_migrate_dataset_historical_metadata")
    migrate_to = ("datasets", "0006_repair_dataset_metadata_keys")

    def setUp(self):
        super().setUp()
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

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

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


class DatasetStorageUriMigrationTests(TransactionTestCase):
    migrate_from = ("datasets", "0006_repair_dataset_metadata_keys")
    migrate_to = ("datasets", "0009_dataset_s3_uri_unique_for_s3")

    def setUp(self):
        super().setUp()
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

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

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
class DatasetS3UriLengthMigrationTests(TransactionTestCase):
    migrate_from = ("datasets", "0009_dataset_s3_uri_unique_for_s3")
    migrate_to = ("datasets", "0010_alter_dataset_s3_uri")

    def setUp(self):
        super().setUp()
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
            role=User.UserRole.ADMINISTRATOR,
            account=account,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=account)

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_patch_omitting_reference_preserves_historical_values(self):
        Dataset = self.apps.get_model("datasets", "Dataset")
        dataset = Dataset.objects.get(pk=self.dataset.pk)
        expected_reference = dataset.storage_uri

        response = self.client.patch(
            f"/api/v1/datasets/{dataset.pk}/",
            {"name": "Nombre actualizado", "metadata": {"preserved": False}},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content.decode())

        dataset.refresh_from_db()
        self.assertEqual(dataset.name, "Nombre actualizado")
        self.assertEqual(dataset.storage_uri, expected_reference)
        self.assertEqual(dataset.s3_uri, expected_reference)
        self.assertEqual(dataset.metadata, {"preserved": False})
        self.assertEqual(dataset.file_format, ".CSV")
        self.assertEqual(dataset.size_bytes, 1500)
        self.assertEqual(dataset.file_count, 8)
