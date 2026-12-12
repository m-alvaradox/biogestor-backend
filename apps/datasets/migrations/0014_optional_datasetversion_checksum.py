from django.db import migrations, models

import apps.datasets.validators


class Migration(migrations.Migration):
    dependencies = [
        ("datasets", "0013_datasetversion_label_constraints"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="datasetversion",
            name="dataset_version_checksum_hex",
        ),
        migrations.AlterField(
            model_name="datasetversion",
            name="checksum",
            field=models.CharField(
                blank=True,
                max_length=64,
                null=True,
                validators=[apps.datasets.validators.validate_checksum],
            ),
        ),
        migrations.AddConstraint(
            model_name="datasetversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("checksum__isnull", True))
                | models.Q(("checksum__regex", r"\A[0-9a-f]{64}\Z")),
                name="dataset_version_checksum_hex",
            ),
        ),
    ]
