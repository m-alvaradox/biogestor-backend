from django.db import migrations


def _available_key(metadata, key):
    if key not in metadata:
        return key

    index = 2
    candidate = f"{key}_{index}"
    while candidate in metadata:
        index += 1
        candidate = f"{key}_{index}"
    return candidate


def _repair_metadata(value):
    if isinstance(value, dict):
        reserved_keys = {key for key in value if isinstance(key, str) and key.strip()}
        occupied_keys = {key: None for key in reserved_keys}
        repaired = {}

        for key, nested_value in value.items():
            if isinstance(key, str) and key.strip():
                repaired[key] = _repair_metadata(nested_value)
                continue

            occupied_keys.update(repaired)
            replacement = _available_key(occupied_keys, "metadata_key")
            repaired[replacement] = _repair_metadata(nested_value)

        return repaired

    if isinstance(value, list):
        return [_repair_metadata(item) for item in value]

    return value


def _repair_dataset_metadata(apps, schema_editor):
    Dataset = apps.get_model("datasets", "Dataset")
    database = schema_editor.connection.alias

    for dataset in Dataset.objects.using(database).all().iterator():
        Dataset.objects.using(database).filter(pk=dataset.pk).update(
            metadata=_repair_metadata(dataset.metadata)
        )


class Migration(migrations.Migration):
    dependencies = [
        ("datasets", "0005_migrate_dataset_historical_metadata"),
    ]

    operations = [
        migrations.RunPython(_repair_dataset_metadata, migrations.RunPython.noop),
    ]
