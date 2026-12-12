from uuid import NAMESPACE_URL, uuid5

from django.db import migrations


def populate_statuses(apps, schema_editor):
    database = schema_editor.connection.alias
    versions = apps.get_model("ml_models", "ModelVersion").objects.using(database)
    entries = apps.get_model("catalogs", "CatalogEntry").objects.using(database)
    for code in ("experimental", "evaluation", "approved", "obsolete"):
        pending = versions.filter(status=code, status_entry__isnull=True)
        if not pending.exists():
            continue
        identifier = uuid5(NAMESPACE_URL, f"biogestor:model_status:{code}")
        if not entries.filter(pk=identifier, category="model_status").exists():
            raise RuntimeError(f"Falta la entrada model_status para {code}.")
        pending.update(status_entry_id=identifier)
    if versions.filter(status_entry__isnull=True).exists():
        raise RuntimeError("Hay versiones de modelo sin un estado de catálogo asignado.")


class Migration(migrations.Migration):
    dependencies = [("ml_models", "0011_modelversion_status_entry")]
    operations = [migrations.RunPython(populate_statuses, migrations.RunPython.noop)]
