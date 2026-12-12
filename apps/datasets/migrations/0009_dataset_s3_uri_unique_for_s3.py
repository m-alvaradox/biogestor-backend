from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("datasets", "0008_copy_dataset_storage_uri"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="dataset",
            name="dataset_unique_s3_uri",
        ),
        migrations.AddConstraint(
            model_name="dataset",
            constraint=models.UniqueConstraint(
                fields=("s3_uri",),
                condition=models.Q(("s3_uri__startswith", "s3://")),
                name="dataset_unique_s3_uri",
                violation_error_message="Ya existe un dataset con esta referencia de S3.",
            ),
        ),
    ]
