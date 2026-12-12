from uuid import NAMESPACE_URL, uuid5

from django.db import migrations


MODEL_STATUSES = (
    ("experimental", "Experimental"),
    ("evaluation", "En evaluación"),
    ("approved", "Aprobado"),
    ("obsolete", "Obsoleto"),
)


def seed_statuses(apps, schema_editor):
    entries = apps.get_model("catalogs", "CatalogEntry").objects.using(
        schema_editor.connection.alias
    )
    for index, (code, name) in enumerate(MODEL_STATUSES, start=1):
        entries.get_or_create(
            pk=uuid5(NAMESPACE_URL, f"biogestor:model_status:{code}"),
            defaults={"category": "model_status", "name": name, "sort_order": index * 10},
        )


def remove_statuses(apps, schema_editor):
    ids = [uuid5(NAMESPACE_URL, f"biogestor:model_status:{code}") for code, _ in MODEL_STATUSES]
    apps.get_model("catalogs", "CatalogEntry").objects.using(schema_editor.connection.alias).filter(
        pk__in=ids
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("catalogs", "0003_catalog_hierarchy_trigger")]
    operations = [migrations.RunPython(seed_statuses, remove_statuses)]
