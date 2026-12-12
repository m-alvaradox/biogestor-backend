from uuid import NAMESPACE_URL, uuid5

from django.db import migrations


MODEL_TYPES = (
    ("classification", "Classification", 10),
    ("regression", "Regression", 20),
    ("detection", "Detection", 30),
    ("segmentation", "Segmentation", 40),
    ("tracking", "Tracking", 50),
)


def seed_model_types(apps, schema_editor):
    CatalogEntry = apps.get_model("catalogs", "CatalogEntry")
    database = schema_editor.connection.alias
    for slug, name, sort_order in MODEL_TYPES:
        CatalogEntry.objects.using(database).update_or_create(
            id=uuid5(NAMESPACE_URL, f"biogestor:model_type:{slug}"),
            defaults={
                "category": "model_type",
                "name": name,
                "parent_id": None,
                "is_active": True,
                "sort_order": sort_order,
            },
        )


def remove_model_types(apps, schema_editor):
    CatalogEntry = apps.get_model("catalogs", "CatalogEntry")
    database = schema_editor.connection.alias
    ids = [uuid5(NAMESPACE_URL, f"biogestor:model_type:{slug}") for slug, _, _ in MODEL_TYPES]
    CatalogEntry.objects.using(database).filter(id__in=ids).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("catalogs", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_model_types, remove_model_types),
    ]
