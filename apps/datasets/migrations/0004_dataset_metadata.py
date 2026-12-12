from django.db import migrations, models

import apps.datasets.validators


class Migration(migrations.Migration):
    dependencies = [
        ("datasets", "0003_datasetversion"),
    ]

    operations = [
        migrations.AddField(
            model_name="dataset",
            name="metadata",
            field=models.JSONField(
                blank=True,
                default=dict,
                validators=[apps.datasets.validators.validate_dataset_metadata],
            ),
        ),
    ]
