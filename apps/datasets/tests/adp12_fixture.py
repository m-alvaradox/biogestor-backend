"""Synthetic pre-ADP records for the PostgreSQL restore rehearsal."""

from dataclasses import dataclass
from uuid import UUID

from django.db import transaction

LEGACY_TARGET = ("ml_models", "0002_require_training_usage")
DATASET_URI = "s3://biogestor-seed/adp12/original/"
ARTIFACT_URI = "s3://biogestor-seed/adp12/model/v7/model.bin"
MODEL_ID = UUID("0a9b8c7d-6e5f-4a3b-8c1d-0e9f8a7b6c5d")
MODEL_VERSION_ID = UUID("6f1c2a4e-8b1d-4c3a-9e2f-1a2b3c4d5e6f")
SNAPSHOT_IDS = (
    UUID("ab54e8e4-187a-4222-8222-e5bee2e3b5dc"),
    UUID("ab54e8e4-187a-4222-8222-e5bee2e3b5dd"),
)


@dataclass(frozen=True)
class LegacyRecords:
    author_id: int
    dataset_id: int


def create_legacy_records(apps):
    User = apps.get_model("users", "User")
    Dataset = apps.get_model("datasets", "Dataset")
    snapshot_model = apps.get_model("datasets", "DatasetVersion")
    Model = apps.get_model("ml_models", "Model")
    version_model = apps.get_model("ml_models", "ModelVersion")
    usage_model = apps.get_model("ml_models", "ModelVersionDatasetVersion")

    with transaction.atomic():
        author = User.objects.create(name="Autora de ensayo", email="adp12@example.test")
        dataset = Dataset.objects.create(
            name="Grabaciones históricas",
            type="audio",
            status="processing",
            owner=author,
            species="Tilapia",
            type_metadata={"species": "Etiqueta anterior", "samples": [1, False, None]},
            description="Descripción histórica",
            s3_uri=DATASET_URI,
            file_count=2,
        )
        model = Model.objects.create(
            id=MODEL_ID,
            slug="adp12",
            name="Modelo histórico",
            type="classification",
            category="computational",
        )
        version = version_model.objects.create(
            id=MODEL_VERSION_ID,
            model=model,
            version_number=7,
            version_label="2.1.0",
            status="approved",
            artifact_uri=ARTIFACT_URI,
            checksum="c" * 64,
            created_by=author,
            metrics={"accuracy": 0.83},
        )
        for number, snapshot_id in enumerate(SNAPSHOT_IDS, start=1):
            snapshot = snapshot_model.objects.create(
                id=snapshot_id,
                dataset=dataset,
                version_number=number,
                storage_uri=f"{DATASET_URI}v{number}/manifest.json",
                checksum=str(number) * 64,
                metadata={"sequence": number},
                created_by=author,
            )
            usage_model.objects.create(
                model_version=version,
                dataset_version=snapshot,
                usage_type="training" if number == 1 else "validation",
            )
    return LegacyRecords(author.pk, dataset.pk)
