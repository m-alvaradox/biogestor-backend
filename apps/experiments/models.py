"""Experimental results and the exact model and dataset versions they evaluate."""

import math
from uuid import uuid4

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from apps.ml_models.models import MetricDefinition


class Experiment(models.Model):
    class Status(models.TextChoices):
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    external_id = models.CharField(max_length=150)
    name = models.CharField(max_length=255)
    model_version = models.ForeignKey(
        "ml_models.ModelVersion", on_delete=models.PROTECT, related_name="experiments"
    )
    submitted_by = models.ForeignKey(
        "users.User", on_delete=models.PROTECT, related_name="submitted_experiments"
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.COMPLETED)
    executed_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    duration_seconds = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    metadata = models.JSONField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["submitted_by", "external_id"], name="experiment_submitter_external_id"
            ),
            models.CheckConstraint(
                condition=~models.Q(external_id="") & ~models.Q(name=""),
                name="experiment_identifiers_nonempty",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["completed", "failed"]),
                name="experiment_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(duration_seconds__gte=0),
                name="experiment_duration_nonnegative",
            ),
        ]

    def __str__(self):
        return self.name


class ExperimentDataset(models.Model):
    """An evaluation dataset version, independent of training links."""

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    experiment = models.ForeignKey(
        Experiment, on_delete=models.CASCADE, related_name="dataset_usages"
    )
    dataset_version = models.ForeignKey(
        "datasets.DatasetVersion", on_delete=models.PROTECT, related_name="experiment_usages"
    )
    usage = models.CharField(max_length=20, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["experiment", "dataset_version"], name="experiment_dataset_unique_version"
            ),
        ]


def matches_metric_type(value, data_type):
    """Validate a scalar JSON value using the same rules as the database."""
    types = MetricDefinition.DataType
    if data_type == types.INTEGER:
        return type(value) is int or (type(value) is float and value.is_integer())
    if data_type == types.DECIMAL:
        return type(value) is int or (type(value) is float and math.isfinite(value))
    if data_type == types.STRING:
        return isinstance(value, str)
    return data_type == types.BOOLEAN and isinstance(value, bool)


class MetricValue(models.Model):
    """A typed result for one definition of the evaluated model."""

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    experiment = models.ForeignKey(
        Experiment, on_delete=models.CASCADE, related_name="metric_values"
    )
    metric_definition = models.ForeignKey(
        MetricDefinition, on_delete=models.PROTECT, related_name="metric_values"
    )
    # An empty string is valid when the metric definition expects text.
    value = models.JSONField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["experiment", "metric_definition"],
                name="experiment_metric_unique_definition",
            ),
        ]

    def clean(self):
        # full_clean() reports invalid or missing foreign keys before checking these rules.
        try:
            definition = self.metric_definition
            model_id = self.experiment.model_version.model_id
        except ObjectDoesNotExist:
            return
        if definition.model_id != model_id:
            raise ValidationError(
                {"metric_definition": "La métrica debe pertenecer al modelo evaluado."}
            )
        if not matches_metric_type(self.value, definition.data_type):
            raise ValidationError({"value": "El valor no coincide con el tipo de la métrica."})
