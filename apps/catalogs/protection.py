"""Catalog labels that the application code depends on.

The API resolves legacy codes and default values through these stable UUIDs, so
they cannot be deleted. The defaults used when a client omits the label cannot be
deactivated either.
"""

from apps.ml_models.catalog_defaults import (
    LEGACY_MODEL_TYPE_IDS,
    MODEL_SUBTYPES,
    MODEL_TYPES,
    model_subtype_id,
    model_type_id,
)
from apps.ml_models.models import MODEL_STATUS_IDS, ModelVersionStatus

from .defaults import DATASET_LABEL_CODES, dataset_label_id

_MODEL_TYPE_IDS = {model_type_id(code) for code in MODEL_TYPES} | LEGACY_MODEL_TYPE_IDS

SYSTEM_LABEL_IDS = frozenset(
    set(DATASET_LABEL_CODES)
    | _MODEL_TYPE_IDS
    | {model_subtype_id(parent, code) for parent in _MODEL_TYPE_IDS for code in MODEL_SUBTYPES}
    | set(MODEL_STATUS_IDS.values())
)

DEFAULT_LABEL_IDS = frozenset(
    {
        dataset_label_id("dataset_status", "active"),
        MODEL_STATUS_IDS[ModelVersionStatus.EXPERIMENTAL],
    }
)
