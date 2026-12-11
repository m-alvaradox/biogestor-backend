from uuid import NAMESPACE_URL, uuid5

MODEL_TYPES = {
    "computational": "Computacional",
    "statistical": "Estadístico",
    "unclassified": "Sin tipo histórico",
}
MODEL_SUBTYPES = {
    "classification": "Clasificación",
    "regression": "Regresión",
    "detection": "Detección",
    "segmentation": "Segmentación",
    "tracking": "Seguimiento",
}


def model_type_id(code):
    return uuid5(NAMESPACE_URL, f"biogestor:model_type:{code}")


def model_subtype_id(parent_id, code):
    return uuid5(NAMESPACE_URL, f"biogestor:model_subtype:{parent_id}:{code}")


LEGACY_MODEL_TYPE_IDS = {model_type_id(code) for code in MODEL_SUBTYPES}


def find_model_type(catalog, code):
    return (
        catalog.filter(pk=model_type_id(code)).first()
        or catalog.filter(category="model_type", name=MODEL_TYPES[code]).first()
    )


def ensure_model_catalog(catalog):
    for code, name in MODEL_TYPES.items():
        parent = find_model_type(catalog, code)
        if parent is None:
            parent, _ = catalog.get_or_create(
                category="model_type",
                name=name,
                parent_id=None,
                defaults={"id": model_type_id(code), "is_active": code != "unclassified"},
            )
        for index, (subtype, label) in enumerate(MODEL_SUBTYPES.items(), start=1):
            if legacy_subtype(catalog, parent.pk, subtype) is not None:
                continue
            catalog.get_or_create(
                category="model_subtype",
                parent_id=parent.pk,
                name=label,
                defaults={
                    "id": model_subtype_id(parent.pk, subtype),
                    "is_active": code != "unclassified",
                    "sort_order": index * 10,
                },
            )


def legacy_subtype(catalog, parent_id, code):
    entries = catalog.filter(category="model_subtype", parent_id=parent_id)
    return (
        entries.filter(pk=model_subtype_id(parent_id, code)).first()
        or entries.filter(name=MODEL_SUBTYPES[code]).first()
    )
