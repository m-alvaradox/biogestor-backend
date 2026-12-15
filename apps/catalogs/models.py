from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import models

NAME_PATTERN = r"(?s)\A\S(?:.*\S)?\Z"


class CatalogEntry(models.Model):
    class Category(models.TextChoices):
        DATASET_TYPE = "dataset_type", "Dataset type"
        DATASET_STATUS = "dataset_status", "Dataset status"
        MODEL_TYPE = "model_type", "Model type"
        MODEL_SUBTYPE = "model_subtype", "Model subtype"
        MODEL_STATUS = "model_status", "Model status"
        METRIC_UNIT = "metric_unit", "Metric unit"
        DEPARTMENT = "department", "Department"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    category = models.CharField(max_length=50, choices=Category.choices)
    name = models.CharField(max_length=100)
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
    )
    is_active = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    category__in=[
                        "dataset_type",
                        "dataset_status",
                        "model_type",
                        "model_subtype",
                        "model_status",
                        "metric_unit",
                        "department",
                    ]
                ),
                name="catalog_entry_category_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(name__regex=NAME_PATTERN),
                name="catalog_entry_name_format",
            ),
            models.CheckConstraint(
                condition=(models.Q(category="model_subtype") & models.Q(parent__isnull=False))
                | (~models.Q(category="model_subtype") & models.Q(parent__isnull=True)),
                name="catalog_entry_parent_category",
            ),
            models.UniqueConstraint(
                fields=["category", "parent", "name"],
                nulls_distinct=False,
                name="catalog_entry_unique_name",
            ),
        ]
        indexes = [
            models.Index(
                fields=["category", "is_active", "sort_order", "name"],
                name="catalog_entry_query_idx",
            )
        ]

    def clean(self):
        super().clean()
        if self.parent_id:
            parent = self.parent
            if self.category != self.Category.MODEL_SUBTYPE:
                raise ValidationError({"parent": "Solo los subtipos pueden tener padre."})
            if parent.category != self.Category.MODEL_TYPE:
                raise ValidationError({"parent": "El padre debe ser un tipo de modelo."})
        elif self.category == self.Category.MODEL_SUBTYPE:
            raise ValidationError({"parent": "Cada subtipo debe tener un tipo de modelo."})

    def __str__(self):
        return self.name


class OrganizationSettings(models.Model):
    id = models.SmallIntegerField(primary_key=True, default=1, editable=False)
    name = models.CharField(max_length=150)
    updated_by = models.ForeignKey(
        "users.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(id=1),
                name="organization_settings_singleton",
            ),
        ]
