"""Platform users, as defined in the class diagram."""

from django.conf import settings
from django.db import models
from django.db.models.functions import Concat


class Permission(models.Model):
    """One delegable operation on a platform resource."""

    code = models.CharField(max_length=100, unique=True)
    name = models.CharField(max_length=150)
    resource = models.CharField(max_length=100)
    operation = models.CharField(max_length=50)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=("resource", "operation"), name="unique_permission_resource_operation"
            ),
            models.CheckConstraint(
                condition=models.Q(code=Concat("resource", models.Value("."), "operation")),
                name="permission_code_matches_resource_operation",
            ),
        ]

    def __str__(self):
        return self.code


class Role(models.Model):
    """A named set of delegable permissions with a stable code."""

    code = models.CharField(max_length=30, primary_key=True)
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    permissions = models.ManyToManyField(Permission, blank=True, related_name="roles")

    class Meta:
        ordering = ["name"]

    def allows(self, resource, operation):
        return (
            self.is_active
            and self.permissions.filter(resource=resource, operation=operation).exists()
        )

    def __str__(self):
        return self.name


class User(models.Model):
    """Person responsible for datasets and other assets.

    Credentials live in the linked Django account (``account``), so the
    password is hashed and checked by ``django.contrib.auth``. The role stores
    the profile’s delegable permissions.
    """

    class UserRole(models.TextChoices):
        # Stable code for the legacy platform administrator.
        ADMINISTRATOR = "administrator", "Administrator"

    class UserStatus(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    name = models.CharField(max_length=150)
    email = models.EmailField(unique=True, null=True, blank=True)
    role = models.ForeignKey(
        Role,
        on_delete=models.PROTECT,
        db_column="role",
        default=UserRole.ADMINISTRATOR,
        related_name="profiles",
    )
    # Compatibility label kept for profiles created before catalog departments.
    dept = models.CharField(max_length=100, blank=True)
    department = models.ForeignKey(
        "catalogs.CatalogEntry",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        limit_choices_to={"category": "department"},
        related_name="user_profiles",
    )
    status = models.CharField(max_length=20, choices=UserStatus.choices, default=UserStatus.ACTIVE)
    account = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="profile",
        help_text="Django account that stores the password. Empty means the user cannot log in.",
    )

    class Meta:
        ordering = ["name"]

    @property
    def is_active(self):
        return self.status == self.UserStatus.ACTIVE

    def __str__(self):
        return f"{self.name} <{self.email}>" if self.email else self.name
