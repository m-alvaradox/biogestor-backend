from django.db import migrations, models

import apps.datasets.validators


class Migration(migrations.Migration):
    dependencies = [
        ("ml_models", "0002_require_training_usage"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="modelversion",
            name="ml_model_version_label_format",
        ),
        migrations.AlterField(
            model_name="modelversion",
            name="version_label",
            field=models.CharField(
                blank=True,
                max_length=100,
                null=True,
                validators=[apps.datasets.validators.validate_version_label],
            ),
        ),
    ]
