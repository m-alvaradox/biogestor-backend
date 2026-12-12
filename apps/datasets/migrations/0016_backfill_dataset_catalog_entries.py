from uuid import NAMESPACE_URL, uuid5

from django.db import migrations


def backfill_labels(apps, schema_editor):
    database = schema_editor.connection.alias
    datasets = apps.get_model("datasets", "Dataset").objects.using(database)
    entries = apps.get_model("catalogs", "CatalogEntry").objects.using(database)
    for field, codes in (
        ("type", ("audio", "image", "video", "csv", "text", "other")),
        ("status", ("active", "processing", "archived", "error")),
    ):
        entry_field = f"{field}_entry_id"
        category = f"dataset_{field}"
        for code in codes:
            identifier = uuid5(NAMESPACE_URL, f"biogestor:{category}:{code}")
            pending = datasets.filter(**{field: code, f"{entry_field}__isnull": True})
            if pending.exists():
                if not entries.filter(pk=identifier, category=category).exists():
                    raise RuntimeError(f"Falta la etiqueta histórica {category}:{code}.")
                pending.update(**{entry_field: identifier})


class Migration(migrations.Migration):
    dependencies = [("datasets", "0015_dataset_catalog_entries")]
    operations = [migrations.RunPython(backfill_labels, migrations.RunPython.noop)]
