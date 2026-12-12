from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("datasets", "0016_backfill_dataset_catalog_entries")]

    operations = [
        migrations.AddField(
            model_name="dataset",
            name="metadata_types",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
