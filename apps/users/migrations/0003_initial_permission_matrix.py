from django.db import migrations

from apps.users.permission_matrix import apply_initial_matrix


def load_matrix(apps, schema_editor):
    apply_initial_matrix(
        apps.get_model("users", "Role"),
        apps.get_model("users", "AccessPermission"),
    )


class Migration(migrations.Migration):
    dependencies = [
        ("users", "0002_role_accesspermission_user_password"),
    ]

    operations = [
        migrations.RunPython(load_matrix, migrations.RunPython.noop),
    ]
