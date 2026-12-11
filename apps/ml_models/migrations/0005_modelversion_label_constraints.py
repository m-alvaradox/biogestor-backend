from django.db import migrations, models

import apps.datasets.validators


class Migration(migrations.Migration):
    dependencies = [
        ("ml_models", "0004_populate_modelversion_version_label"),
    ]

    operations = [
        migrations.AlterField(
            model_name="modelversion",
            name="version_label",
            field=models.CharField(
                max_length=100,
                validators=[apps.datasets.validators.validate_version_label],
            ),
        ),
        migrations.AddConstraint(
            model_name="modelversion",
            constraint=models.UniqueConstraint(
                fields=("model", "version_label"),
                name="ml_model_version_label_unique",
            ),
        ),
        migrations.AddConstraint(
            model_name="modelversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("version_label__regex", r"(?s)\A\S(?:.*\S)?\Z")),
                name="ml_model_version_label_format",
            ),
        ),
    ]
