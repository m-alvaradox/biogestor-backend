from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from apps.catalogs.models import CatalogEntry
from apps.datasets.models import Dataset, DatasetVersion
from apps.users.models import User

from .models import MetricDefinition, Model, ModelVersion, ModelVersionDatasetVersion


class MetricDefinitionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        model_type = CatalogEntry.objects.create(category="model_type", name="Tipo de prueba")
        cls.model = Model.objects.create(
            slug="metric-model", name="Metric model", type_entry=model_type
        )
        cls.other_model = Model.objects.create(
            slug="other-model", name="Other model", type_entry=model_type
        )
        cls.unit = CatalogEntry.objects.create(category="metric_unit", name="Unidad de prueba")
        status = CatalogEntry.objects.create(category="model_status", name="Estado de prueba")
        author = User.objects.create(name="Autor", email="metric-author@example.com")
        dataset = Dataset.objects.create(name="Audios de prueba", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="v1",
            storage_uri="s3://models/audio/v1/manifest.json",
            checksum="a" * 64,
            created_by=author,
        )
        cls.versions = [
            ModelVersion.objects.create(
                model=cls.model,
                version_number=number,
                version_label=f"v{number}",
                status_entry=status,
                artifact_uri=f"s3://models/metric-model/v{number}/artifact",
                created_by=author,
                metrics={"mae": value},
            )
            for number, value in enumerate((2.5, None), start=1)
        ]
        ModelVersionDatasetVersion.objects.bulk_create(
            [
                ModelVersionDatasetVersion(
                    model_version=version, dataset_version=snapshot, usage_type="training"
                )
                for version in cls.versions
            ]
        )
        cls.definition = MetricDefinition.objects.create(
            model=cls.model,
            key="mae",
            name="Error absoluto medio",
            data_type="decimal",
            unit=cls.unit,
        )

    def test_two_versions_share_one_definition_and_its_catalog_unit(self):
        for version in self.versions:
            definition = version.model.metric_definitions.get(key="mae")
            self.assertEqual(definition.pk, self.definition.pk)
            self.assertEqual(definition.unit.name, self.unit.name)

    def test_key_is_unique_within_a_model(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            MetricDefinition.objects.create(
                model=self.model, key="mae", name="Duplicada", data_type="decimal"
            )
        definition = MetricDefinition.objects.create(
            model=self.other_model, key="mae", name="Sin unidad", data_type="integer"
        )
        self.assertIsNone(definition.unit_id)
        definition.delete()

    def test_used_definition_cannot_be_deleted_even_through_a_queryset(self):
        with self.assertRaises(ProtectedError), transaction.atomic():
            self.definition.delete()
        with self.assertRaises(ProtectedError), transaction.atomic():
            self.model.metric_definitions.all().delete()
        self.assertTrue(self.model.metric_definitions.filter(pk=self.definition.pk).exists())
        self.versions[1].refresh_from_db()
        self.assertEqual(self.versions[1].metrics, {"mae": None})

    def test_unit_must_be_a_metric_unit_and_is_protected(self):
        with self.assertRaises(ProtectedError):
            self.unit.delete()
        self.definition.unit = self.model.type_entry
        with self.assertRaises(ValidationError) as error:
            self.definition.full_clean()
        self.assertIn("unit", error.exception.message_dict)
