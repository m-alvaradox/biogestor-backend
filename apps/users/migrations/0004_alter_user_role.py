"""User.role goes from text to a foreign key to Role.

The column keeps its name ("role") and its values ("administrator"), which
already exist in the Role table thanks to migration 0003.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("users", "0003_initial_permission_matrix"),
    ]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="role",
            field=models.ForeignKey(
                db_column="role",
                default="data_scientist",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="users",
                to="users.role",
                to_field="code",
            ),
        ),
    ]
