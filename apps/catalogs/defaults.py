from uuid import NAMESPACE_URL, uuid5

DATASET_CATALOG_DEFAULTS = {
    "dataset_type": {
        "audio": "Audio",
        "image": "Imagen",
        "video": "Video",
        "csv": "CSV",
        "text": "Texto",
        "other": "Otro",
    },
    "dataset_status": {
        "active": "Activo",
        "processing": "Procesando",
        "archived": "Archivado",
        "error": "Error",
    },
}


def dataset_label_id(category, code):
    return uuid5(NAMESPACE_URL, f"biogestor:{category}:{code}")


DATASET_LABEL_CODES = {
    dataset_label_id(category, code): code
    for category, labels in DATASET_CATALOG_DEFAULTS.items()
    for code in labels
}
