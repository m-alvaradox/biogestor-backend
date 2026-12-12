from django.db import migrations, models

import apps.datasets.validators


class Migration(migrations.Migration):
    dependencies = [
        ("datasets", "0006_repair_dataset_metadata_keys"),
    ]

    operations = [
        migrations.AddField(
            model_name="dataset",
            name="storage_uri",
            field=models.CharField(
                blank=True,
                max_length=2048,
                null=True,
                validators=[apps.datasets.validators.validate_storage_uri],
            ),
        ),
    ]
