from uuid import NAMESPACE_URL, uuid5

from django.db import migrations


LABELS = (
    ("metric_unit", "km", "km"),
    ("department", "research", "Investigación"),
)


def seed_labels(apps, schema_editor):
    entries = apps.get_model("catalogs", "CatalogEntry").objects.using(
        schema_editor.connection.alias
    )
    for category, code, name in LABELS:
        if entries.filter(category=category, parent_id=None, name=name).exists():
            continue
        entries.get_or_create(
            pk=uuid5(NAMESPACE_URL, f"biogestor:{category}:{code}"),
            defaults={"category": category, "name": name, "sort_order": 10},
        )


class Migration(migrations.Migration):
    dependencies = [("catalogs", "0008_protect_catalog_hierarchy")]
    # Labels can acquire references or be customized after the upgrade.
    operations = [migrations.RunPython(seed_labels, migrations.RunPython.noop)]
