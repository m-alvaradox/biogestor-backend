import django.db.models.deletion
from django.db import migrations, models

CRUD = ("view", "create", "update", "delete")
RESOURCE_OPERATIONS = {
    "dashboard": ("view",),
    "datasets": CRUD,
    "dataset_versions": CRUD,
    "models": CRUD,
    "model_versions": CRUD,
    "metric_definitions": CRUD,
    "experiments": ("view", "ingest"),
    "integrations": ("view",),
    "catalogs": ("create_inline",),
}

# Delegable equivalents of actions available to the legacy platform administrator.
LEGACY_ADMIN_GRANTS = {
    "datasets": CRUD,
    "dataset_versions": CRUD,
    "models": CRUD,
    "model_versions": ("view", "create", "delete"),
    "catalogs": ("create_inline",),
}


def seed_roles_and_permissions(apps, schema_editor):
    db_alias = schema_editor.connection.alias
    roles = apps.get_model("users", "Role").objects.using(db_alias)
    permissions = apps.get_model("users", "Permission").objects.using(db_alias)
    profiles = apps.get_model("users", "User").objects.using(db_alias)

    administrator, _ = roles.get_or_create(
        code="administrator", defaults={"name": "Administrator"}
    )
    historical_codes = profiles.order_by().values_list("role", flat=True).distinct()
    for code in historical_codes:
        if code != administrator.pk:
            roles.get_or_create(
                code=code,
                defaults={"name": f"Legacy role: {code}", "is_active": False},
            )

    grants = []
    for resource, operations in RESOURCE_OPERATIONS.items():
        for operation in operations:
            permission, _ = permissions.get_or_create(
                code=f"{resource}.{operation}",
                defaults={
                    "name": f"{operation.replace('_', ' ').capitalize()} {resource.replace('_', ' ')}",
                    "resource": resource,
                    "operation": operation,
                },
            )
            if operation in LEGACY_ADMIN_GRANTS.get(resource, ()):
                grants.append(permission)
    administrator.permissions.add(*grants)


class Migration(migrations.Migration):
    dependencies = [("users", "0003_configurable_roles")]

    operations = [
        migrations.RunPython(seed_roles_and_permissions, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="user",
            name="role",
            field=models.ForeignKey(
                db_column="role",
                default="administrator",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="profiles",
                to="users.role",
            ),
        ),
    ]
