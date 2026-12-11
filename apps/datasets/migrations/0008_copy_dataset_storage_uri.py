from django.db import migrations
from django.db.models import F


def _copy_storage_uri(apps, schema_editor):
    Dataset = apps.get_model("datasets", "Dataset")
    database = schema_editor.connection.alias

    Dataset.objects.using(database).filter(storage_uri__isnull=True).update(
        storage_uri=F("s3_uri")
    )


class Migration(migrations.Migration):
    dependencies = [
        ("datasets", "0007_dataset_storage_uri"),
    ]

    operations = [
        migrations.RunPython(_copy_storage_uri, migrations.RunPython.noop),
    ]
