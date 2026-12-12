from django.db import migrations

HISTORICAL_FIELDS = (
    "species",
    "farm",
    "pool",
    "capture_date",
    "license",
)


def _available_key(metadata, key):
    if key not in metadata:
        return key

    index = 2
    candidate = f"{key}_{index}"
    while candidate in metadata:
        index += 1
        candidate = f"{key}_{index}"
    return candidate


def _copy_historical_metadata(apps, schema_editor):
    Dataset = apps.get_model("datasets", "Dataset")

    for dataset in Dataset.objects.all().iterator():
        type_metadata = dataset.type_metadata
        if isinstance(type_metadata, dict):
            metadata = dict(type_metadata)
        elif type_metadata is None:
            metadata = {}
        else:
            metadata = {
                _available_key({}, "type_metadata"): type_metadata,
            }

        for field_name in HISTORICAL_FIELDS:
            value = getattr(dataset, field_name)
            if value is None:
                continue
            if field_name == "capture_date":
                value = value.isoformat()

            key = _available_key(metadata, field_name)
            if key != field_name:
                key = _available_key(metadata, f"legacy_{field_name}")
            metadata[key] = value

        Dataset.objects.filter(pk=dataset.pk).update(metadata=metadata)


class Migration(migrations.Migration):
    dependencies = [
        ("datasets", "0004_dataset_metadata"),
    ]

    operations = [
        migrations.RunPython(_copy_historical_metadata, migrations.RunPython.noop),
    ]
