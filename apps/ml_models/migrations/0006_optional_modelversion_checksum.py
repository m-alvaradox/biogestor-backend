from django.db import migrations, models

import apps.datasets.validators


class Migration(migrations.Migration):
    dependencies = [
        ("ml_models", "0005_modelversion_label_constraints"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="modelversion",
            name="ml_model_version_checksum_hex",
        ),
        migrations.AlterField(
            model_name="modelversion",
            name="checksum",
            field=models.CharField(
                blank=True,
                max_length=64,
                null=True,
                validators=[apps.datasets.validators.validate_checksum],
            ),
        ),
        migrations.AddConstraint(
            model_name="modelversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("checksum__isnull", True))
                | models.Q(("checksum__regex", r"\A[0-9a-f]{64}\Z")),
                name="ml_model_version_checksum_hex",
            ),
        ),
    ]
