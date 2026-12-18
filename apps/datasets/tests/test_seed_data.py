"""Tests del comando seed_data."""

from io import StringIO

from django.apps import apps
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from apps.catalogs.models import CatalogEntry
from apps.experiments.models import Experiment
from apps.ml_models.models import MetricDefinition
from apps.users.models import User

from ..management.commands.seed_data import DATASETS, EXPERIMENTS, USERS
from ..models import Dataset


def run_seed(**options):
    call_command("seed_data", stdout=StringIO(), **options)


@override_settings(DEBUG=True)
class SeedDataTests(TestCase):
    def test_creates_users_and_datasets(self):
        run_seed()

        self.assertEqual(User.objects.count(), len(USERS))
        self.assertEqual(Dataset.objects.count(), len(DATASETS))

    def test_seeded_versions_have_labels(self):
        run_seed()

        for dataset in Dataset.objects.all():
            for version in dataset.versions.all():
                self.assertEqual(version.version_label, f"v{version.version_number}")
                self.assertIsNotNone(version.checksum)

        for model in apps.get_model("ml_models", "Model").objects.all():
            for version in model.versions.all():
                self.assertEqual(version.version_label, f"v{version.version_number}")
                self.assertIsNotNone(version.checksum)

    def test_seeded_models_have_catalog_types(self):
        run_seed()

        model = apps.get_model("ml_models", "Model").objects.get(slug="aquavoice")
        self.assertEqual(model.type, "classification")
        self.assertEqual(model.type_entry.category, "model_type")
        self.assertEqual(model.type_entry.name, "Computacional")
        self.assertEqual(model.subtype_entry.name, "Clasificación")

    def test_seeds_experiments_with_exact_references_and_typed_results(self):
        run_seed()

        self.assertEqual(Experiment.objects.count(), len(EXPERIMENTS))
        for data in EXPERIMENTS:
            with self.subTest(external_id=data["external_id"]):
                experiment = Experiment.objects.get(external_id=data["external_id"])
                usage = experiment.dataset_usages.get()
                self.assertEqual(experiment.submitted_by.email, data["submitted_by"])
                self.assertEqual(experiment.model_version.model.slug, data["model_slug"])
                self.assertEqual(experiment.model_version.version_number, data["model_version"])
                self.assertEqual(experiment.executed_at, data["executed_at"])
                self.assertEqual(
                    experiment.duration_seconds,
                    (data["finished_at"] - data["executed_at"]).total_seconds(),
                )
                self.assertEqual(experiment.status, data["status"])
                self.assertEqual(usage.usage, "test")
                self.assertEqual(usage.dataset_version.dataset.s3_uri, data["dataset"])
                self.assertEqual(usage.dataset_version.version_number, data["dataset_version"])
                self.assertEqual(
                    dict(experiment.metric_values.values_list("metric_definition__key", "value")),
                    data["metrics"],
                )

    def test_second_run_does_not_replace_a_seed_experiment_result(self):
        run_seed()
        experiment = Experiment.objects.get(external_id="seed-aquavoice-20250310")
        result = experiment.metric_values.get(metric_definition__key="accuracy")
        result.value = 0.75
        result.save(update_fields=["value"])

        run_seed()

        result.refresh_from_db()
        self.assertEqual(result.value, 0.75)

    def test_refuses_incompatible_metric_definition_without_overwriting_it(self):
        run_seed()
        Experiment.objects.all().delete()
        definition = MetricDefinition.objects.get(model__slug="aquavoice", key="accuracy")
        definition.data_type = MetricDefinition.DataType.STRING
        definition.save(update_fields=["data_type"])

        with self.assertRaisesMessage(CommandError, "Tipo incompatible para la métrica ficticia"):
            run_seed()

        definition.refresh_from_db()
        self.assertEqual(definition.data_type, MetricDefinition.DataType.STRING)
        self.assertFalse(Experiment.objects.exists())

    def test_refuses_metric_definition_with_a_unit_and_rolls_back_experiment(self):
        run_seed()
        Experiment.objects.all().delete()
        definition = MetricDefinition.objects.get(model__slug="aquavoice", key="f1_score")
        unit = CatalogEntry.objects.create(
            category=CatalogEntry.Category.METRIC_UNIT, name="Unidad incompatible de prueba"
        )
        definition.unit = unit
        definition.save(update_fields=["unit"])

        with self.assertRaisesMessage(CommandError, "Unidad incompatible para la métrica ficticia"):
            run_seed()

        definition.refresh_from_db()
        self.assertEqual(definition.unit_id, unit.pk)
        self.assertFalse(Experiment.objects.exists())

    def test_creates_datasets_with_historical_metadata(self):
        run_seed()

        dataset = Dataset.objects.get(s3_uri="s3://biogestor-seed/tilapia/audio/batch-001/")
        self.assertEqual(
            dataset.metadata,
            {
                "microphone": "Hidrófono genérico",
                "sample_rate": 44100,
                "species": "Tilapia (Oreochromis niloticus)",
                "farm": "Camaronera Demo Norte",
                "pool": "Piscina A-3",
                "capture_date": "2024-10-12",
                "license": "CC BY 4.0",
            },
        )

    def test_second_run_preserves_custom_and_explicitly_empty_metadata(self):
        run_seed()
        custom = Dataset.objects.get(s3_uri="s3://biogestor-seed/tilapia/audio/batch-001/")
        empty = Dataset.objects.get(s3_uri="s3://biogestor-seed/camaron/audio/batch-002/")
        custom.metadata = {"custom": ["preservado", None, 3]}
        custom.save(update_fields=["metadata"])
        empty.metadata = {}
        empty.save(update_fields=["metadata"])

        run_seed()

        custom.refresh_from_db()
        empty.refresh_from_db()
        self.assertEqual(custom.metadata, {"custom": ["preservado", None, 3]})
        self.assertEqual(empty.metadata, {})

    def test_seeded_datasets_keep_storage_uri_alias_in_sync(self):
        run_seed()

        for dataset in Dataset.objects.all():
            self.assertEqual(dataset.storage_uri, dataset.s3_uri)

    def test_running_twice_does_not_duplicate(self):
        run_seed()
        run_seed()

        self.assertEqual(User.objects.count(), len(USERS))
        self.assertEqual(Dataset.objects.count(), len(DATASETS))

    def test_second_run_creates_nothing_in_any_seeded_app(self):
        """Idempotencia global: cubre también los modelos que se agreguen después."""
        seeded_models = [
            model
            for label in ("users", "datasets", "ml_models", "experiments", "observations")
            for model in apps.get_app_config(label).get_models()
        ]

        run_seed()
        first = {model: model.objects.count() for model in seeded_models}
        run_seed()
        second = {model: model.objects.count() for model in seeded_models}

        self.assertEqual(first, second)

    def test_dataset_owners_are_seeded_users(self):
        run_seed()

        with_owner = Dataset.objects.filter(owner__isnull=False)
        self.assertTrue(with_owner.exists())
        for dataset in with_owner:
            self.assertTrue(dataset.owner.email.endswith("@example.com"))

    def test_seeded_datasets_pass_validation(self):
        run_seed()

        for dataset in Dataset.objects.all():
            dataset.full_clean()

    def test_does_not_touch_existing_non_seed_records(self):
        User.objects.create(name="Real", email="real@example.org")

        run_seed()

        self.assertTrue(User.objects.filter(email="real@example.org").exists())


class SeedDataGuardTests(TestCase):
    @override_settings(DEBUG=False)
    def test_refuses_to_run_without_debug(self):
        with self.assertRaises(CommandError):
            run_seed()
        self.assertEqual(Dataset.objects.count(), 0)

    @override_settings(DEBUG=False)
    def test_force_overrides_the_guard(self):
        run_seed(force=True)

        self.assertEqual(Dataset.objects.count(), len(DATASETS))
