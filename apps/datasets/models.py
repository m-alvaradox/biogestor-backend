"""Dataset catalog."""

from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Now

from apps.catalogs.models import CatalogEntry

from .validators import (
    VERSION_LABEL_PATTERN,
    validate_checksum,
    validate_dataset_metadata,
    validate_metadata_object,
    validate_storage_uri,
    validate_temporal_metadata,
    validate_version_label,
)


class Dataset(models.Model):
    """Dataset registered in BioGestor.

    BioGestor does not upload or copy files: it only stores the reference to an
    object or folder that already exists in S3, together with its metadata.
    """

    class DatasetType(models.TextChoices):
        AUDIO = "audio", "Audio"
        IMAGE = "image", "Image"
        VIDEO = "video", "Video"
        CSV = "csv", "CSV"
        TEXT = "text", "Text"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        PROCESSING = "processing", "Processing"
        ARCHIVED = "archived", "Archived"
        ERROR = "error", "Error"

    # Required metadata (PO decision)
    name = models.CharField(max_length=150, null=False)
    type = models.CharField(max_length=20, choices=DatasetType.choices, null=True, blank=True)
    type_entry = models.ForeignKey(
        CatalogEntry,
        db_column="type_id",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="type_datasets",
    )

    # Prototype list view: name, type, researcher (owner), registration date, status
    owner = models.ForeignKey(
        "users.User",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="datasets",
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.ACTIVE, null=True, blank=True
    )
    status_entry = models.ForeignKey(
        CatalogEntry,
        db_column="status_id",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="status_datasets",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Prototype detail view: metadata
    description = models.TextField(blank=True, null=True)
    metadata = models.JSONField(default=dict, blank=True, validators=[validate_dataset_metadata])
    metadata_types = models.JSONField(default=dict, blank=True)
    storage_uri = models.CharField(
        max_length=2048,
        blank=True,
        null=True,
        validators=[validate_storage_uri],
    )
    species = models.CharField(max_length=100, blank=True, null=True)
    farm = models.CharField(max_length=100, blank=True, null=True)
    pool = models.CharField(max_length=50, blank=True, null=True)
    capture_date = models.DateField(null=True, blank=True)
    license = models.CharField(max_length=100, blank=True, null=True)
    # Fields that depend on the type (microphone, sample rate, resolution...)
    type_metadata = models.JSONField(null=True, blank=True)

    # Prototype detail view: storage
    s3_uri = models.CharField(max_length=2048, blank=True, null=True)
    file_format = models.CharField(max_length=30, blank=True, null=True)
    size_bytes = models.PositiveBigIntegerField(null=True, blank=True)
    file_count = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(type__isnull=False) | models.Q(type_entry__isnull=False),
                name="dataset_type_or_catalog_required",
            ),
            models.UniqueConstraint(
                fields=["s3_uri"],
                condition=models.Q(s3_uri__startswith="s3://"),
                name="dataset_unique_s3_uri",
                violation_error_message="Ya existe un dataset con esta referencia de S3.",
            ),
            models.CheckConstraint(
                condition=models.Q(capture_date__isnull=True) | models.Q(capture_date__lte=Now()),
                name="dataset_capture_date_not_in_future",
                violation_error_message="La fecha de captura no puede ser futura.",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.get_type_display()})"

    def clean(self):
        super().clean()
        if not self.type and not self.type_entry_id:
            raise ValidationError({"type": "Indica un tipo de dataset."})
        try:
            validate_temporal_metadata(self.metadata, self.metadata_types)
        except ValidationError as error:
            raise ValidationError({"metadata_types": error.messages}) from error


class DatasetVersion(models.Model):
    """Registered snapshot of a dataset, identified by an existing S3 object."""

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    dataset = models.ForeignKey(Dataset, on_delete=models.PROTECT, related_name="versions")
    version_number = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    version_label = models.CharField(
        max_length=100,
        validators=[validate_version_label],
    )
    storage_uri = models.CharField(max_length=2048)
    checksum = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        validators=[validate_checksum],
    )
    metadata = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        "users.User", on_delete=models.PROTECT, related_name="dataset_versions"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["dataset", "version_number"],
                name="dataset_version_number_unique",
            ),
            models.UniqueConstraint(
                fields=["dataset", "version_label"],
                name="dataset_version_label_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(version_number__gte=1),
                name="dataset_version_number_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(checksum__isnull=True)
                | models.Q(checksum__regex=r"\A[0-9a-f]{64}\Z"),
                name="dataset_version_checksum_hex",
            ),
            models.CheckConstraint(
                condition=models.Q(version_label__regex=VERSION_LABEL_PATTERN),
                name="dataset_version_label_format",
            ),
        ]
        indexes = [
            models.Index(fields=["dataset", "-created_at", "-id"], name="dataset_version_list_idx")
        ]

    def clean(self):
        super().clean()
        errors = {}
        if self.storage_uri and isinstance(self.version_number, int) and self.version_number > 0:
            try:
                validate_storage_uri(self.storage_uri, self.version_number)
            except ValidationError as error:
                errors["storage_uri"] = error
        try:
            validate_metadata_object(self.metadata)
        except ValidationError as error:
            errors["metadata"] = error
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.dataset_id} v{self.version_number}"
