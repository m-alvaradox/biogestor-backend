"""Internal audit trail for relevant platform operations."""

from uuid import uuid4

from django.db import models


class AuditAction(models.TextChoices):
    CREATED = "created", "Created"
    UPDATED = "updated", "Updated"
    DELETED = "deleted", "Deleted"
    ACTIVATED = "activated", "Activated"
    DEACTIVATED = "deactivated", "Deactivated"
    PASSWORD_SET = "password_set", "Password set"
    ISSUED = "issued", "Issued"
    REVOKED = "revoked", "Revoked"
    INGESTED = "ingested", "Ingested"


class AuditResult(models.TextChoices):
    SUCCESS = "success", "Success"
    DENIED = "denied", "Denied"
    FAILURE = "failure", "Failure"


class AuditResource(models.TextChoices):
    ACCOUNT = "users.user", "Account"
    ROLE = "users.role", "Role"
    CATALOG_ENTRY = "catalogs.catalogentry", "Catalog entry"
    ORGANIZATION = "catalogs.organizationsettings", "Organization"
    DATASET = "datasets.dataset", "Dataset"
    DATASET_VERSION = "datasets.datasetversion", "Dataset version"
    MODEL = "ml_models.model", "Model"
    MODEL_VERSION = "ml_models.modelversion", "Model version"
    METRIC = "ml_models.metricdefinition", "Metric definition"
    EXPERIMENT = "experiments.experiment", "Experiment"
    INTEGRATION_TOKEN = "integrations.apitoken", "Integration token"


class AuditLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    actor = models.ForeignKey(
        "users.User", related_name="audit_events", on_delete=models.PROTECT, null=True, blank=True
    )
    action = models.CharField(max_length=50, choices=AuditAction.choices)
    resource_type = models.CharField(max_length=100, choices=AuditResource.choices)
    resource_id = models.CharField(max_length=100, null=True, blank=True)
    result = models.CharField(max_length=20, choices=AuditResult.choices)
    request_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["resource_type", "resource_id"], name="audit_resource_idx")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(action__in=AuditAction.values), name="audit_action_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(result__in=AuditResult.values), name="audit_result_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(resource_type__in=AuditResource.values),
                name="audit_resource_type_valid",
            ),
        ]
