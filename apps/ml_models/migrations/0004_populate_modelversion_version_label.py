from django.db import migrations


def _available_label(reserved, base):
    if base not in reserved:
        return base

    index = 2
    suffix = f"_{index}"
    candidate = f"{base[: 100 - len(suffix)]}{suffix}"
    while candidate in reserved:
        index += 1
        suffix = f"_{index}"
        candidate = f"{base[: 100 - len(suffix)]}{suffix}"
    return candidate


def _populate_labels(apps, schema_editor):
    ModelVersion = apps.get_model("ml_models", "ModelVersion")
    database = schema_editor.connection.alias
    versions = list(ModelVersion.objects.using(database).order_by("model_id", "created_at", "id"))
    reserved_by_parent = {}
    for version in versions:
        label = version.version_label
        if (
            label
            and label.strip() == label
            and len(label) <= 100
        ):
            reserved_by_parent.setdefault(version.model_id, set()).add(label)
    occurrences = {}

    for version in versions:
        reserved = reserved_by_parent.setdefault(version.model_id, set())
        label = version.version_label
        if label and label in reserved:
            key = (version.model_id, label)
            occurrences[key] = occurrences.get(key, 0) + 1
            if occurrences[key] > 1:
                label = _available_label(reserved, label)
                reserved.add(label)
        else:
            label = _available_label(reserved, f"v{version.version_number}")
            reserved.add(label)

        if label != version.version_label:
            ModelVersion.objects.using(database).filter(pk=version.pk).update(version_label=label)


class Migration(migrations.Migration):
    dependencies = [
        ("ml_models", "0003_modelversion_text_labels"),
    ]

    operations = [
        migrations.RunPython(_populate_labels, migrations.RunPython.noop),
    ]
