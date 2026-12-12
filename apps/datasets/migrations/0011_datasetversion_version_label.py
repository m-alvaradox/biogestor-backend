from django.db import migrations, models

import apps.datasets.validators


class Migration(migrations.Migration):
    dependencies = [
        ("datasets", "0010_alter_dataset_s3_uri"),
    ]

    operations = [
        migrations.AddField(
            model_name="datasetversion",
            name="version_label",
            field=models.CharField(
                max_length=100,
                null=True,
                validators=[apps.datasets.validators.validate_version_label],
            ),
        ),
    ]
