from django.db import migrations, models

import apps.datasets.validators


class Migration(migrations.Migration):
    dependencies = [
        ("datasets", "0012_populate_datasetversion_version_label"),
    ]

    operations = [
        migrations.AlterField(
            model_name="datasetversion",
            name="version_label",
            field=models.CharField(
                max_length=100,
                validators=[apps.datasets.validators.validate_version_label],
            ),
        ),
        migrations.AddConstraint(
            model_name="datasetversion",
            constraint=models.UniqueConstraint(
                fields=("dataset", "version_label"),
                name="dataset_version_label_unique",
            ),
        ),
        migrations.AddConstraint(
            model_name="datasetversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("version_label__regex", r"(?s)\A\S(?:.*\S)?\Z")),
                name="dataset_version_label_format",
            ),
        ),
    ]
