from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models import JSONField, ProtectedError, Value
from django.test import TestCase, TransactionTestCase

from apps.datasets.models import DatasetVersion
from apps.ml_models.models import MetricDefinition, ModelVersion

from .models import Experiment, ExperimentDataset, MetricValue


def create_references(registry=apps):
    profiles = registry.get_model("users", "User").objects
    roles = registry.get_model("users", "Role").objects
    catalogs = registry.get_model("catalogs", "CatalogEntry").objects
    datasets = registry.get_model("datasets", "Dataset").objects
    snapshots = registry.get_model("datasets", "DatasetVersion").objects
    models = registry.get_model("ml_models", "Model").objects
    revisions = registry.get_model("ml_models", "ModelVersion").objects
    training_links = registry.get_model("ml_models", "ModelVersionDatasetVersion").objects
    definitions = registry.get_model("ml_models", "MetricDefinition").objects

    role, _ = roles.get_or_create(code="administrator", defaults={"name": "Administrator"})
    author = profiles.create(name="Autora de versiones", email="author@example.com", role=role)
    sender = profiles.create(name="Remitente de resultados", email="sender@example.com", role=role)
    other_sender = profiles.create(
        name="Segundo remitente", email="other-sender@example.com", role=role
    )
    model_type = catalogs.create(category="model_type", name="Tipo para evaluación")
    model_status = catalogs.create(category="model_status", name="Estado para evaluación")
    unit = catalogs.create(category="metric_unit", name="Unidad para evaluación")
    training_dataset = datasets.create(name="Entrenamiento", type="csv", owner=author)
    evaluation_dataset = datasets.create(name="Evaluación", type="csv", owner=author)
    training_version = snapshots.create(
        dataset=training_dataset,
        version_number=1,
        version_label="v1",
        storage_uri="s3://experiments-fixtures/training/v1/",
        created_by=author,
    )
    evaluation_versions = [
        snapshots.create(
            dataset=evaluation_dataset,
            version_number=number,
            version_label=f"v{number}",
            storage_uri=f"s3://experiments-fixtures/evaluation/v{number}/",
            created_by=author,
        )
        for number in (1, 2)
    ]
    model = models.create(slug="evaluation-model", name="Modelo evaluado", type_entry=model_type)
    other_model = models.create(slug="other-model", name="Otro modelo", type_entry=model_type)
    with transaction.atomic():
        model_versions = []
        for number in (1, 2):
            revision = revisions.create(
                model=model,
                version_number=number,
                version_label=f"v{number}",
                status_entry=model_status,
                created_by=author,
                artifact_uri=f"s3://experiments-fixtures/model/v{number}/",
                metrics={"historical_score": 0.83},
            )
            training_links.create(
                model_version=revision, dataset_version=training_version, usage_type="training"
            )
            model_versions.append(revision)

    metric = definitions.create(
        model=model, key="precision", name="Precisión", data_type="decimal", unit=unit
    )
    return SimpleNamespace(
        author=author,
        sender=sender,
        other_sender=other_sender,
        model=model,
        other_model=other_model,
        model_versions=model_versions,
        training_version=training_version,
        evaluation_versions=evaluation_versions,
        metric=metric,
    )


def create_experiment(references, **fields):
    experiment_data = {
        "external_id": "evaluation-001",
        "name": "Evaluación de prueba",
        "model_version": references.model_versions[1],
        "submitted_by": references.sender,
    }
    experiment_data.update(fields)
    with transaction.atomic():
        experiment = Experiment.objects.create(**experiment_data)
        ExperimentDataset.objects.create(
            experiment=experiment, dataset_version=references.evaluation_versions[0], usage="test"
        )
    return experiment


class ExperimentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.references = create_references()
        cls.experiment = create_experiment(
            cls.references, duration_seconds=Decimal("1.250"), metadata={"source": "synthetic"}
        )

    def test_preserves_exact_model_dataset_versions_and_sender(self):
        references = self.references
        experiment = Experiment.objects.get(pk=self.experiment.pk)
        ExperimentDataset.objects.create(
            experiment=experiment, dataset_version=references.evaluation_versions[1]
        )

        self.assertEqual(experiment.model_version_id, references.model_versions[1].pk)
        self.assertNotEqual(experiment.model_version_id, references.model_versions[0].pk)
        self.assertEqual(experiment.submitted_by_id, references.sender.pk)
        self.assertEqual(experiment.duration_seconds, Decimal("1.250"))
        self.assertEqual(experiment.metadata, {"source": "synthetic"})
        self.assertEqual(experiment.status, "completed")
        self.assertCountEqual(
            experiment.dataset_usages.values_list("dataset_version_id", "usage"),
            [
                (references.evaluation_versions[0].pk, "test"),
                (references.evaluation_versions[1].pk, None),
            ],
        )
        training_ids = experiment.model_version.dataset_usages.values_list(
            "dataset_version_id", flat=True
        )
        self.assertEqual(
            list(training_ids),
            [references.training_version.pk],
        )

    def test_external_id_is_unique_for_each_sender(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_experiment(self.references)
        other = create_experiment(self.references, submitted_by=self.references.other_sender)
        self.assertEqual(other.external_id, self.experiment.external_id)

    def test_experiment_rejects_negative_duration_and_invalid_status(self):
        for fields in ({"duration_seconds": Decimal("-0.001")}, {"status": "unknown"}):
            with (
                self.subTest(fields=fields),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                create_experiment(self.references, external_id="invalid", **fields)

    def test_dataset_and_metric_are_unique_within_experiment(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ExperimentDataset.objects.create(
                experiment=self.experiment,
                dataset_version=self.references.evaluation_versions[0],
                usage="validation",
            )
        MetricValue.objects.create(
            experiment=self.experiment, metric_definition=self.references.metric, value=0.91
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            MetricValue.objects.create(
                experiment=self.experiment, metric_definition=self.references.metric, value=0.92
            )

    def test_accepts_compatible_json_scalar_types(self):
        values = {
            "integer": 4.0,
            "decimal": 0.91,
            "string": "cpu",
            "boolean": False,
        }
        for data_type, value in values.items():
            with self.subTest(data_type=data_type):
                definition = MetricDefinition.objects.create(
                    model=self.references.model, key=data_type, name=data_type, data_type=data_type
                )
                result = MetricValue.objects.create(
                    experiment=self.experiment, metric_definition=definition, value=value
                )
                result.refresh_from_db()
                self.assertIs(type(result.value), type(value))
                self.assertEqual(result.value, value)
                self.assertEqual(definition.metric_values.get().pk, result.pk)

    def test_clean_rejects_type_and_model_mismatches_before_writing(self):
        references = self.references
        definition = MetricDefinition.objects.create(
            model=references.model, key="note", name="Nota", data_type="string"
        )
        result = MetricValue(experiment=self.experiment, metric_definition=definition, value="")
        result.full_clean()
        result.value = False
        with self.assertRaises(ValidationError) as error:
            result.full_clean()
        self.assertIn("value", error.exception.message_dict)

        definition.model = references.other_model
        definition.save(update_fields=["model"])
        result.value = "ok"
        with self.assertRaises(ValidationError) as error:
            result.full_clean()
        self.assertIn("metric_definition", error.exception.message_dict)

    def test_rejects_incompatible_metric_values_and_definitions(self):
        integer = MetricDefinition.objects.create(
            model=self.references.model, key="count", name="Conteo", data_type="integer"
        )
        other_model_metric = MetricDefinition.objects.create(
            model=self.references.other_model,
            key=self.references.metric.key,
            name="Definición ajena",
            data_type="decimal",
        )
        invalid_values = (
            (integer, 1.25),
            (integer, True),
            (self.references.metric, False),
            (self.references.metric, "0.9"),
            (self.references.metric, {}),
            (self.references.metric, []),
            (self.references.metric, Value(None, output_field=JSONField())),
            (other_model_metric, 0.9),
        )
        for definition, value in invalid_values:
            with (
                self.subTest(metric=definition.pk, value=value),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                MetricValue.objects.bulk_create(
                    [
                        MetricValue(
                            experiment=self.experiment, metric_definition=definition, value=value
                        )
                    ]
                )
        self.assertFalse(self.experiment.metric_values.exists())

    def test_rejects_nonexistent_references_and_rolls_back_the_experiment(self):
        references = self.references
        for field in (
            "model_version_id",
            "submitted_by_id",
            "dataset_version_id",
            "metric_definition_id",
        ):
            missing_reference = {
                "model_version_id": references.model_versions[0].pk,
                "submitted_by_id": references.sender.pk,
                "dataset_version_id": references.evaluation_versions[0].pk,
                "metric_definition_id": references.metric.pk,
            }
            missing_reference[field] = (
                references.sender.pk + 10000 if field == "submitted_by_id" else uuid4()
            )
            with self.subTest(field=field), self.assertRaises(IntegrityError), transaction.atomic():
                experiment = Experiment.objects.create(
                    external_id="missing-reference",
                    name="Evaluación con referencia inexistente",
                    model_version_id=missing_reference["model_version_id"],
                    submitted_by_id=missing_reference["submitted_by_id"],
                )
                ExperimentDataset.objects.create(
                    experiment=experiment,
                    dataset_version_id=missing_reference["dataset_version_id"],
                )
                MetricValue.objects.create(
                    experiment=experiment,
                    metric_definition_id=missing_reference["metric_definition_id"],
                    value=0.91,
                )
                connection.check_constraints()
        self.assertFalse(Experiment.objects.filter(external_id="missing-reference").exists())

    def test_protects_referenced_versions_sender_and_metric(self):
        references = self.references
        result = MetricValue.objects.create(
            experiment=self.experiment, metric_definition=references.metric, value=0.91
        )
        usage = self.experiment.dataset_usages.get()
        protected_references = (
            (references.model_versions[1], self.experiment),
            (references.evaluation_versions[0], usage),
            (references.sender, self.experiment),
            (references.metric, result),
        )
        for referenced, dependent in protected_references:
            with self.subTest(model=referenced._meta.label):
                with self.assertRaises(ProtectedError) as error, transaction.atomic():
                    referenced.delete()
                self.assertIn(dependent, error.exception.protected_objects)

    def test_blocks_historical_changes_that_would_reinterpret_results(self):
        references = self.references
        MetricValue.objects.create(
            experiment=self.experiment, metric_definition=references.metric, value=0.91
        )
        definitions = MetricDefinition.objects.filter(pk=references.metric.pk)
        edits = (
            (
                Experiment.objects.filter(pk=self.experiment.pk),
                {"model_version": references.model_versions[0]},
            ),
            (
                ModelVersion.objects.filter(pk=references.model_versions[1].pk),
                {"model": references.other_model},
            ),
            (definitions, {"model": references.other_model}),
            (definitions, {"key": "new-precision"}),
            (definitions, {"data_type": "string"}),
            (definitions, {"unit": None}),
        )
        for queryset, fields in edits:
            with (
                self.subTest(fields=fields),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                queryset.update(**fields)
        self.assertEqual(definitions.update(name="Precisión revisada", is_active=False), 1)


class ExperimentTransactionsTests(TransactionTestCase):
    def setUp(self):
        self.references = create_references()

    def test_requires_dataset_at_commit_and_rolls_back_partial_result(self):
        references = self.references
        with self.assertRaises(IntegrityError), transaction.atomic():
            experiment = Experiment.objects.create(
                external_id="missing-dataset",
                name="Evaluación incompleta",
                model_version=references.model_versions[1],
                submitted_by=references.sender,
            )
            MetricValue.objects.create(
                experiment=experiment, metric_definition=references.metric, value=0.91
            )
        self.assertFalse(Experiment.objects.exists())
        self.assertFalse(MetricValue.objects.exists())

    def test_cannot_move_or_delete_last_dataset_but_can_delete_whole_experiment(self):
        experiment = create_experiment(self.references)
        other = create_experiment(self.references, external_id="evaluation-002")
        with self.assertRaises(IntegrityError) as moved, transaction.atomic():
            experiment.dataset_usages.update(
                experiment=other, dataset_version=self.references.evaluation_versions[1]
            )
        self.assertEqual(
            moved.exception.__cause__.diag.constraint_name, "experiment_requires_dataset"
        )
        with self.assertRaises(IntegrityError) as deleted, transaction.atomic():
            experiment.dataset_usages.all().delete()
        self.assertEqual(
            deleted.exception.__cause__.diag.constraint_name, "experiment_requires_dataset"
        )

        dataset_version_id = experiment.dataset_usages.get().dataset_version_id
        experiment.delete()
        self.assertTrue(DatasetVersion.objects.filter(pk=dataset_version_id).exists())
        self.assertEqual(other.dataset_usages.count(), 1)

    def test_concurrent_removals_cannot_leave_experiment_without_datasets(self):
        experiment = create_experiment(self.references)
        ExperimentDataset.objects.create(
            experiment=experiment, dataset_version=self.references.evaluation_versions[1]
        )
        usage_ids = list(experiment.dataset_usages.values_list("pk", flat=True))
        ready = Barrier(len(usage_ids))

        def remove(usage_id):
            try:
                with transaction.atomic():
                    ExperimentDataset.objects.filter(pk=usage_id).delete()
                    ready.wait(timeout=10)
            except IntegrityError as error:
                return error.__cause__.diag.constraint_name
            finally:
                connections.close_all()
            return "removed"

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(remove, usage_ids))

        self.assertCountEqual(results, ["removed", "experiment_requires_dataset"])
        self.assertEqual(experiment.dataset_usages.count(), 1)


class ExperimentMigrationTests(TransactionTestCase):
    def migrate_latest(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_migration_preserves_existing_references_and_legacy_metrics(self):
        executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate_latest)
        old_targets = [
            target for target in executor.loader.graph.leaf_nodes() if target[0] != "experiments"
        ]
        executor.migrate([*old_targets, ("experiments", None)])
        references = create_references(executor.loader.project_state(old_targets).apps)
        self.migrate_latest()

        old_model_version_id = references.model_versions[1].pk
        old_dataset_version_id = references.evaluation_versions[1].pk
        with transaction.atomic():
            experiment = Experiment.objects.create(
                external_id="after-migration",
                name="Evaluación con referencias históricas",
                model_version_id=old_model_version_id,
                submitted_by_id=references.sender.pk,
            )
            ExperimentDataset.objects.create(
                experiment=experiment, dataset_version_id=old_dataset_version_id
            )
            MetricValue.objects.create(
                experiment=experiment, metric_definition_id=references.metric.pk, value=0.91
            )

        stored = Experiment.objects.get(pk=experiment.pk)
        self.assertEqual(stored.model_version_id, old_model_version_id)
        self.assertEqual(stored.model_version.metrics, {"historical_score": 0.83})
        self.assertEqual(stored.dataset_usages.get().dataset_version_id, old_dataset_version_id)
        self.assertEqual(stored.submitted_by_id, references.sender.pk)
        self.assertEqual(stored.metric_values.get().metric_definition_id, references.metric.pk)
