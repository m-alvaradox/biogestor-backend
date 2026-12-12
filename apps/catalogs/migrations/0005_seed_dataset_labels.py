from uuid import NAMESPACE_URL, uuid5

from django.db import migrations


LABELS = {
    "dataset_type": (
        ("audio", "Audio"),
        ("image", "Imagen"),
        ("video", "Video"),
        ("csv", "CSV"),
        ("text", "Texto"),
        ("other", "Otro"),
    ),
    "dataset_status": (
        ("active", "Activo"),
        ("processing", "Procesando"),
        ("archived", "Archivado"),
        ("error", "Error"),
    ),
}


def seed_labels(apps, schema_editor):
    entries = apps.get_model("catalogs", "CatalogEntry").objects.using(
        schema_editor.connection.alias
    )
    for category, labels in LABELS.items():
        for index, (code, name) in enumerate(labels, start=1):
            entries.get_or_create(
                pk=uuid5(NAMESPACE_URL, f"biogestor:{category}:{code}"),
                defaults={"category": category, "name": name, "sort_order": index * 10},
            )


def remove_labels(apps, schema_editor):
    ids = [
        uuid5(NAMESPACE_URL, f"biogestor:{category}:{code}")
        for category, labels in LABELS.items()
        for code, _ in labels
    ]
    apps.get_model("catalogs", "CatalogEntry").objects.using(schema_editor.connection.alias).filter(
        pk__in=ids
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("catalogs", "0004_seed_model_statuses")]
    operations = [migrations.RunPython(seed_labels, remove_labels)]
