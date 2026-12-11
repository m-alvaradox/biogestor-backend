from uuid import NAMESPACE_URL, uuid5

from django.db import migrations


MODEL_TYPE_IDS = {
    code: uuid5(NAMESPACE_URL, f"biogestor:model_type:{code}")
    for code in ("classification", "regression", "detection", "segmentation", "tracking")
}


def populate_model_types(apps, schema_editor):
    CatalogEntry = apps.get_model("catalogs", "CatalogEntry")
    Model = apps.get_model("ml_models", "Model")
    database = schema_editor.connection.alias

    entries = {
        entry.pk
        for entry in CatalogEntry.objects.using(database).filter(
            category="model_type",
            pk__in=MODEL_TYPE_IDS.values(),
        )
    }
    missing = set(MODEL_TYPE_IDS.values()) - entries
    if missing:
        raise RuntimeError(f"Faltan entradas model_type requeridas: {sorted(map(str, missing))}")

    affected = []
    for model in Model.objects.using(database).all().iterator():
        type_id = MODEL_TYPE_IDS.get(model.type)
        if type_id is None:
            affected.append(str(model.pk))
            continue
        Model.objects.using(database).filter(pk=model.pk).update(type_entry_id=type_id)

    if affected:
        raise RuntimeError(
            "No se pudieron mapear los modelos con type inesperado: " + ", ".join(affected)
        )


class Migration(migrations.Migration):
    dependencies = [
        ("ml_models", "0007_model_catalog_fields"),
    ]

    operations = [
        migrations.RunPython(populate_model_types, migrations.RunPython.noop),
    ]
