from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("datasets", "0009_dataset_s3_uri_unique_for_s3"),
    ]

    operations = [
        migrations.AlterField(
            model_name="dataset",
            name="s3_uri",
            field=models.CharField(blank=True, max_length=2048, null=True),
        ),
    ]
