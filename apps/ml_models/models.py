"""Catálogo y versionado de modelos de ML."""

from uuid import NAMESPACE_URL, uuid4, uuid5

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models.deletion import ProtectedError
from django.db.models.signals import pre_delete
from django.dispatch import receiver

from apps.catalogs.models import CatalogEntry
from apps.datasets.validators import (
    VERSION_LABEL_PATTERN,
    validate_checksum,
    validate_storage_uri,
    validate_version_label,
)

SLUG_PATTERN = r"\A[a-z0-9]+(-[a-z0-9]+)*\Z"
SHORT_TEXT_PATTERN = r"(?s)\A\S(.*\S)?\Z"


class ModelType(models.TextChoices):
    CLASSIFICATION = "classification", "Classification"
    REGRESSION = "regression", "Regression"
    DETECTION = "detection", "Detection"
    SEGMENTATION = "segmentation", "Segmentation"
    TRACKING = "tracking", "Tracking"


class ModelCategory(models.TextChoices):
    STATISTICAL = "statistical", "Statistical"
    COMPUTATIONAL = "computational", "Computational"


class ModelVersionStatus(models.TextChoices):
    EXPERIMENTAL = "experimental", "Experimental"
    EVALUATION = "evaluation", "Evaluation"
    APPROVED = "approved", "Approved"
    OBSOLETE = "obsolete", "Obsolete"


MODEL_STATUS_IDS = {
    code: uuid5(NAMESPACE_URL, f"biogestor:model_status:{code}")
    for code in ModelVersionStatus.values
}
MODEL_STATUS_CODES = {identifier: code for code, identifier in MODEL_STATUS_IDS.items()}


class DatasetUsageType(models.TextChoices):
    TRAINING = "training", "Training"
    VALIDATION = "validation", "Validation"
    TEST = "test", "Test"


class Model(models.Model):
    """Logical catalog entry identified by a stable slug."""

    Type = ModelType
    Category = ModelCategory

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    slug = models.CharField(max_length=80, validators=[RegexValidator(SLUG_PATTERN)])
    name = models.CharField(max_length=160, validators=[RegexValidator(SHORT_TEXT_PATTERN)])
    type = models.CharField(max_length=20, choices=Type.choices, null=True, blank=True)
    type_entry = models.ForeignKey(
        CatalogEntry,
        db_column="type_id",
        on_delete=models.PROTECT,
        related_name="type_models",
    )
    subtype_entry = models.ForeignKey(
        CatalogEntry,
        db_column="subtype_id",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="subtype_models",
    )
    description = models.CharField(max_length=2000, null=True, blank=True)
    owner = models.ForeignKey(
        "users.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="ml_models",
        limit_choices_to={"status": "active"},
    )
    # Preserved for historical records. Model writes now use the catalog relations.
    category = models.CharField(max_length=20, choices=Category.choices, null=True, blank=True)
    legacy_catalog_assignment = models.JSONField(default=dict, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["slug"], name="ml_model_slug_unique"),
            models.CheckConstraint(
                condition=models.Q(slug__regex=SLUG_PATTERN), name="ml_model_slug_format"
            ),
            models.CheckConstraint(
                condition=models.Q(name__regex=SHORT_TEXT_PATTERN), name="ml_model_name_format"
            ),
            models.CheckConstraint(
                condition=models.Q(type__isnull=True) | models.Q(type__in=ModelType.values),
                name="ml_model_type_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(description=""), name="ml_model_description_nonempty"
            ),
            models.CheckConstraint(
                condition=models.Q(category__isnull=True)
                | models.Q(category__in=ModelCategory.values),
                name="ml_model_category_valid",
            ),
        ]
        indexes = [models.Index(fields=["-created_at", "-id"], name="ml_model_list_idx")]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        errors = {}
        if self.type_entry_id and self.type_entry.category != CatalogEntry.Category.MODEL_TYPE:
            errors["type_entry"] = "El tipo debe pertenecer al catálogo model_type."
        if self.subtype_entry_id:
            if self.subtype_entry.category != CatalogEntry.Category.MODEL_SUBTYPE:
                errors["subtype_entry"] = "El subtipo debe pertenecer al catálogo model_subtype."
            elif self.type_entry_id and self.subtype_entry.parent_id != self.type_entry_id:
                errors["subtype_entry"] = "El subtipo debe pertenecer al tipo seleccionado."
        if errors:
            raise ValidationError(errors)


class MetricDefinition(models.Model):
    """A named metric shared by all versions of a model."""

    class DataType(models.TextChoices):
        INTEGER = "integer", "Integer"
        DECIMAL = "decimal", "Decimal"
        STRING = "string", "String"
        BOOLEAN = "boolean", "Boolean"

    class OptimizationDirection(models.TextChoices):
        MAXIMIZE = "maximize", "Maximize"
        MINIMIZE = "minimize", "Minimize"
        NEUTRAL = "neutral", "Neutral"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    model = models.ForeignKey(Model, on_delete=models.CASCADE, related_name="metric_definitions")
    name = models.CharField(max_length=150, validators=[RegexValidator(SHORT_TEXT_PATTERN)])
    key = models.CharField(max_length=100, validators=[RegexValidator(SHORT_TEXT_PATTERN)])
    data_type = models.CharField(max_length=20, choices=DataType.choices)
    unit = models.ForeignKey(
        CatalogEntry,
        on_delete=models.PROTECT,
        related_name="metric_definitions",
        limit_choices_to={"category": CatalogEntry.Category.METRIC_UNIT},
        null=True,
        blank=True,
    )
    is_required = models.BooleanField(default=False)
    optimization_direction = models.CharField(
        max_length=20, choices=OptimizationDirection.choices, null=True, blank=True
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["model", "key"], name="metric_definition_model_key"),
            models.CheckConstraint(
                condition=models.Q(data_type__in=["integer", "decimal", "string", "boolean"]),
                name="metric_definition_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(optimization_direction__isnull=True)
                | models.Q(optimization_direction__in=["maximize", "minimize", "neutral"]),
                name="metric_definition_direction_valid",
            ),
        ]

    def __str__(self):
        return self.name

    def has_legacy_values(self, *, using=None):
        return (
            ModelVersion.objects.using(using)
            .alias(
                metrics_shape=models.Func(
                    "metrics", function="jsonb_typeof", output_field=models.CharField()
                )
            )
            .filter(model_id=self.model_id, metrics_shape="object", metrics__has_key=self.key)
            .exists()
        )


class ModelVersion(models.Model):
    """Versioned model artifact and its recorded build and evaluation metadata."""

    Status = ModelVersionStatus

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    model = models.ForeignKey(Model, on_delete=models.PROTECT, related_name="versions")
    version_number = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    version_label = models.CharField(
        max_length=100,
        validators=[validate_version_label],
    )
    algorithm = models.CharField(
        max_length=160, blank=True, null=True, validators=[RegexValidator(SHORT_TEXT_PATTERN)]
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.EXPERIMENTAL, null=True
    )
    status_entry = models.ForeignKey(
        CatalogEntry,
        db_column="status_id",
        on_delete=models.PROTECT,
        related_name="model_versions",
    )
    metrics = models.JSONField(default=dict, blank=True)
    parameters = models.JSONField(default=dict, blank=True)
    artifact_uri = models.CharField(max_length=2048)
    checksum = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        validators=[validate_checksum],
    )
    created_by = models.ForeignKey(
        "users.User", on_delete=models.PROTECT, related_name="model_versions"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    dataset_versions = models.ManyToManyField(
        "datasets.DatasetVersion",
        through="ModelVersionDatasetVersion",
        related_name="model_versions",
    )

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["model", "version_number"], name="ml_model_version_number_unique"
            ),
            models.UniqueConstraint(
                fields=["model", "version_label"], name="ml_model_version_label_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(version_number__gte=1), name="ml_model_version_number_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(version_label__regex=VERSION_LABEL_PATTERN),
                name="ml_model_version_label_format",
            ),
            models.CheckConstraint(
                condition=models.Q(algorithm__isnull=True)
                | models.Q(algorithm__regex=SHORT_TEXT_PATTERN),
                name="ml_model_version_algorithm_format",
            ),
            models.CheckConstraint(
                condition=models.Q(status__isnull=True)
                | models.Q(status__in=ModelVersionStatus.values),
                name="ml_model_version_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(checksum__isnull=True)
                | models.Q(checksum__regex=r"\A[0-9a-f]{64}\Z"),
                name="ml_model_version_checksum_hex",
            ),
        ]
        indexes = [
            models.Index(fields=["model", "-created_at", "-id"], name="ml_version_list_idx"),
            models.Index(
                fields=["model", "status_entry", "-created_at", "-id"],
                name="ml_version_status_list_idx",
            ),
        ]

    def __str__(self):
        return f"{self.model_id} v{self.version_number}"

    def clean(self):
        super().clean()
        if (
            self.status_entry_id
            and self.status_entry.category != CatalogEntry.Category.MODEL_STATUS
        ):
            raise ValidationError({"status_entry": "El estado debe pertenecer a model_status."})
        try:
            validate_storage_uri(self.artifact_uri, self.version_number)
        except ValidationError as error:
            raise ValidationError({"artifact_uri": error.messages}) from error


@receiver(pre_delete, sender=MetricDefinition)
def protect_historical_metric_definition(sender, instance, using, **kwargs):
    if instance.has_legacy_values(using=using):
        raise ProtectedError(
            "No se puede eliminar una definición con valores históricos.", [instance]
        )


class ModelVersionDatasetVersion(models.Model):
    """The recorded use of one dataset snapshot by a model version."""

    UsageType = DatasetUsageType

    model_version = models.ForeignKey(
        ModelVersion, on_delete=models.PROTECT, related_name="dataset_usages"
    )
    dataset_version = models.ForeignKey(
        "datasets.DatasetVersion", on_delete=models.PROTECT, related_name="model_usages"
    )
    usage_type = models.CharField(max_length=20, choices=UsageType.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["model_version", "dataset_version"], name="ml_model_version_dataset_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(usage_type__in=DatasetUsageType.values),
                name="ml_model_version_dataset_usage_valid",
            ),
        ]
