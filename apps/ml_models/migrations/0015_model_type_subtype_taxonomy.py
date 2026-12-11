from uuid import NAMESPACE_URL, uuid5

from django.db import migrations

TYPES = {
    "computational": "Computacional",
    "statistical": "Estadístico",
    "unclassified": "Sin tipo histórico",
}
SUBTYPES = {
    "classification": "Clasificación",
    "regression": "Regresión",
    "detection": "Detección",
    "segmentation": "Segmentación",
    "tracking": "Seguimiento",
}


def forwards(apps, schema_editor):
    alias = schema_editor.connection.alias
    catalog = apps.get_model("catalogs", "CatalogEntry").objects.using(alias)
    models = apps.get_model("ml_models", "Model").objects.using(alias)
    parents = {}
    subtypes = {}
    for code, label in TYPES.items():
        active = code != "unclassified"
        parent, _ = catalog.get_or_create(
            category="model_type",
            name=label,
            parent_id=None,
            defaults={
                "id": uuid5(NAMESPACE_URL, f"biogestor:model_type:{code}"),
                "is_active": active,
            },
        )
        parents[code] = parent.pk
        for index, (subtype, name) in enumerate(SUBTYPES.items(), start=1):
            entry, _ = catalog.get_or_create(
                category="model_subtype",
                parent_id=parent.pk,
                name=name,
                defaults={
                    "id": uuid5(NAMESPACE_URL, f"biogestor:model_subtype:{parent.pk}:{subtype}"),
                    "is_active": active,
                    "sort_order": index * 10,
                },
            )
            subtypes[parent.pk, subtype] = entry.pk

    legacy_ids = {
        uuid5(NAMESPACE_URL, f"biogestor:model_type:{code}"): code for code in SUBTYPES
    }
    copied_subtypes = {}
    historical = models.filter(type_entry_id__in=legacy_ids).select_related("subtype_entry")
    for model in historical.iterator():
        original = model.subtype_entry
        parent_id = parents[model.category or "unclassified"]
        subtype_id = subtypes[parent_id, legacy_ids[model.type_entry_id]]
        if original is not None:
            key = (parent_id, original.pk)
            if key not in copied_subtypes:
                entry, _ = catalog.get_or_create(
                    category="model_subtype",
                    parent_id=parent_id,
                    name=original.name,
                    defaults={
                        "id": uuid5(
                            NAMESPACE_URL, f"biogestor:model_subtype:{parent_id}:{original.pk}"
                        ),
                        "is_active": original.is_active and model.category is not None,
                        "sort_order": original.sort_order,
                    },
                )
                copied_subtypes[key] = entry.pk
            subtype_id = copied_subtypes[key]
        models.filter(pk=model.pk).update(
            type_entry_id=parent_id,
            subtype_entry_id=subtype_id,
            legacy_catalog_assignment={
                "type_id": str(model.type_entry_id),
                "subtype_id": str(original.pk) if original is not None else None,
                "type": model.type,
            },
        )


def backwards(apps, schema_editor):
    models = apps.get_model("ml_models", "Model").objects.using(schema_editor.connection.alias)
    for model in models.exclude(legacy_catalog_assignment={}).iterator():
        history = model.legacy_catalog_assignment
        models.filter(pk=model.pk).update(
            type_entry_id=history["type_id"],
            subtype_entry_id=history["subtype_id"],
            type=history["type"],
            legacy_catalog_assignment={},
        )


class Migration(migrations.Migration):
    dependencies = [
        ("catalogs", "0005_seed_dataset_labels"),
        ("ml_models", "0014_model_legacy_catalog_assignment"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
