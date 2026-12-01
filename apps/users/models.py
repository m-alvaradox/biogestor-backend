"""Platform users, roles and access permissions."""

from django.contrib.auth.hashers import check_password, make_password
from django.db import models


class AccessPermission(models.Model):
    """Operation allowed on a resource (e.g. datasets + create)."""

    class Action(models.TextChoices):
        VIEW = "view", "Consultar"
        CREATE = "create", "Crear"
        UPDATE = "update", "Actualizar"
        DELETE = "delete", "Eliminar"
        APPROVE = "approve", "Aprobar / cambiar estado"

    resource = models.CharField(max_length=50)
    action = models.CharField(max_length=20, choices=Action.choices)
    description = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["resource", "action"]
        constraints = [
            models.UniqueConstraint(
                fields=["resource", "action"],
                name="unique_access_permission",
            ),
        ]

    def __str__(self):
        return f"{self.resource}:{self.action}"


class Role(models.Model):
    """Configurable role. Its permissions live in the database, not in the code."""

    code = models.SlugField(max_length=30, unique=True)
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    permissions = models.ManyToManyField(
        AccessPermission,
        blank=True,
        related_name="roles",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class User(models.Model):
    """Person with access to BioGestor."""

    class UserStatus(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    # Same database column as before ("role"), now linked to the Role table by its code.
    # New users get the role with the fewest permissions.
    role = models.ForeignKey(
        Role,
        on_delete=models.PROTECT,
        to_field="code",
        db_column="role",
        default="data_scientist",
        related_name="users",
    )
    dept = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=20, choices=UserStatus.choices, default=UserStatus.ACTIVE)
    password = models.CharField(max_length=128, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} <{self.email}>"

    # --- Authentication -----------------------------------------------------
    @property
    def is_authenticated(self):
        return True

    @property
    def is_anonymous(self):
        return False

    @property
    def is_active(self):
        return self.status == self.UserStatus.ACTIVE

    def set_password(self, raw_password):
        self.password = make_password(raw_password)

    def check_password(self, raw_password):
        return check_password(raw_password, self.password)

    # --- Authorization ------------------------------------------------------
    def has_access(self, resource, action):
        """Return True if the user's role allows `action` on `resource`."""
        if not self.is_active or not self.role.is_active:
            return False
        if not hasattr(self, "_access_cache"):
            self._access_cache = set(self.role.permissions.values_list("resource", "action"))
        return (resource, action) in self._access_cache
