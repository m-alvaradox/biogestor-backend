from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, timedelta
from threading import Barrier
from unittest import skipUnless
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, connections, transaction
from django.db.models import ProtectedError
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from apps.catalogs.models import CatalogEntry
from apps.datasets.models import Dataset, DatasetVersion
from apps.users.models import Role, User
from apps.users.testing import ensure_administrator_role

from .catalog_defaults import ensure_model_catalog, model_subtype_id, model_type_id
from .models import MODEL_STATUS_IDS, Model, ModelVersion, ModelVersionDatasetVersion

CHECKSUM = "abcdef0123456789" * 4
COMPUTATIONAL_ID = model_type_id("computational")
STATISTICAL_ID = model_type_id("statistical")
UNCLASSIFIED_ID = model_type_id("unclassified")
PAYLOAD = {
    "slug": "aqua-voice",
    "name": "AquaVoice",
    "type": "classification",
    "type_entry_id": COMPUTATIONAL_ID,
}
API_PAYLOAD = {
    "slug": "aqua-voice",
    "name": "AquaVoice",
    "type": "classification",
}


def ensure_model_types():
    ensure_model_catalog(CatalogEntry.objects)
    for code, name in ModelVersion.Status.choices:
        CatalogEntry.objects.get_or_create(
            pk=MODEL_STATUS_IDS[code],
            defaults={"category": CatalogEntry.Category.MODEL_STATUS, "name": name},
        )


@override_settings(DEBUG=False)
class ModelAPITests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        accounts = get_user_model().objects
        cls.admin = User.objects.create(
            name="Administradora",
            email="model-admin@example.com",
            account=accounts.create_user(username="model-admin"),
        )
        cls.reader = User.objects.create(
            name="Lector",
            email="model-reader@example.com",
            account=accounts.create_user(username="model-reader"),
            role=Role.objects.create(code="data_scientist", name="Ciencia de datos"),
        )
        cls.inactive = User.objects.create(
            name="Perfil inactivo",
            email="model-inactive@example.com",
            account=accounts.create_user(username="model-inactive"),
            status=User.UserStatus.INACTIVE,
        )
        cls.collection = reverse("model-list")

    def setUp(self):
        ensure_model_types()
        self.authenticate(self.admin)

    def authenticate(self, profile):
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(profile.account)}"
        )

    def detail_url(self, pk):
        return reverse("model-detail", args=[pk])

    def assert_problem(self, response, status):
        self.assertEqual(response.status_code, status, response.content.decode())
        self.assertEqual(response["Content-Type"], "application/problem+json")
        problem = response.json()
        self.assertEqual(problem["status"], status)
        self.assertEqual(str(UUID(problem["request_id"])), problem["request_id"])
        return problem

    def test_lists_no_versions_for_a_new_model(self):
        model = Model.objects.create(**PAYLOAD)
        url = reverse("model-version-list", args=[model.pk])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"items": [], "next_cursor": None})

    def test_registers_algorithm_and_catalog_status_with_exact_dataset_versions(self):
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Audios", type="audio")
        first = self.create_snapshot(dataset, 1)
        second = self.create_snapshot(dataset, 2)
        first.version_label = "corte-junio"
        first.save(update_fields=["version_label"])
        second.version_label = "v2.0.1"
        second.save(update_fields=["version_label"])
        entry = CatalogEntry.objects.create(category="model_status", name="En revisión")
        inactive = CatalogEntry.objects.create(
            category="model_status", name="Retirado", is_active=False
        )
        url = reverse("model-version-list", args=[model.pk])
        usages = [
            {"dataset_version_id": str(first.pk), "usage_type": "training"},
            {"dataset_version_id": str(second.pk), "usage_type": "validation"},
        ]
        payload = {
            "version_label": "revision-a",
            "algorithm": "Regresión logística",
            "artifact_uri": "https://example.org/modelo",
            "status_id": str(entry.pk),
            "dataset_usages": usages,
        }

        for field, value in (
            ("status_id", str(inactive.pk)),
            ("status_id", str(COMPUTATIONAL_ID)),
            ("algorithm", " "),
        ):
            with self.subTest(field=field, value=value):
                response = self.client.post(url, {**payload, field: value}, format="json")
                problem = self.assert_problem(response, 422)
                self.assertIn(f"/{field}", {error["field"] for error in problem["errors"]})
        self.assertFalse(model.versions.exists())

        response = self.client.post(url, payload, format="json")
        self.assertEqual(response.status_code, 201, response.content.decode())
        version = response.json()
        self.assertEqual(version["status_id"], str(entry.pk))
        self.assertIsNone(version["status"])
        self.assertIsNone(version["checksum"])
        self.assertEqual(version["algorithm"], payload["algorithm"])
        self.assertCountEqual(
            version["dataset_usages"],
            [
                {
                    **usage,
                    "dataset_version_number": snapshot.version_number,
                    "dataset_version_label": snapshot.version_label,
                    "dataset": {"id": dataset.pk, "name": dataset.name},
                }
                for usage, snapshot in zip(usages, (first, second), strict=True)
            ],
        )
        self.assertEqual(version["metrics"], {})
        self.assertEqual(self.client.get(response["Location"]).json(), version)

        default = self.client.post(
            url,
            {
                key: value
                for key, value in payload.items()
                if key not in {"status_id", "version_label"}
            }
            | {"version_label": "revision-b"},
            format="json",
        )
        self.assertEqual(default.status_code, 201, default.content.decode())
        self.assertEqual(default.json()["status"], "experimental")
        self.assertEqual(default.json()["status_id"], str(MODEL_STATUS_IDS["experimental"]))
        listing = self.client.get(url, {"status_id": str(entry.pk)})
        self.assertEqual(listing.status_code, 200, listing.content.decode())
        self.assertEqual(listing.json()["items"], [version])
        legacy_listing = self.client.get(url, {"status": "experimental"})
        self.assertEqual(legacy_listing.status_code, 200, legacy_listing.content.decode())
        self.assertEqual(legacy_listing.json()["items"], [default.json()])
        catalog = self.client.get(reverse("catalog-entry-list", args=["model_status"]))
        self.assertEqual(catalog.status_code, 200)
        ids = {item["id"] for item in catalog.json()["items"]}
        self.assertIn(str(entry.pk), ids)
        self.assertNotIn(str(inactive.pk), ids)

    def test_lists_only_versions_of_the_requested_model(self):
        model = Model.objects.create(**PAYLOAD)
        other = Model.objects.create(**{**PAYLOAD, "slug": "otro-modelo"})
        dataset = Dataset.objects.create(name="Audios de prueba", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )

        with transaction.atomic():
            for parent in (model, other):
                version = ModelVersion.objects.create(
                    model=parent,
                    status_entry_id=MODEL_STATUS_IDS["experimental"],
                    version_number=1,
                    version_label="v1",
                    artifact_uri=f"s3://biogestor-seed/models/{parent.slug}/v1/model.bin",
                    checksum=CHECKSUM,
                    created_by=self.admin,
                )
                ModelVersionDatasetVersion.objects.create(
                    model_version=version, dataset_version=snapshot, usage_type="training"
                )

        expected = model.versions.get()
        response = self.client.get(reverse("model-version-list", args=[model.pk]))

        self.assertEqual(response.status_code, 200)
        items = response.json()["items"]
        self.assertEqual([item["id"] for item in items], [str(expected.pk)])
        self.assertEqual(items[0]["artifact_uri"], expected.artifact_uri)
        self.assertEqual(
            items[0]["dataset_usages"],
            [
                {
                    "dataset_version_id": str(snapshot.pk),
                    "dataset_version_number": 1,
                    "dataset_version_label": "v1",
                    "dataset": {"id": dataset.pk, "name": dataset.name},
                    "usage_type": "training",
                }
            ],
        )

    @override_settings(DATASET_VERSION_ALLOWED_S3_BUCKETS={"biogestor-seed"})
    def test_registers_version_with_artifact_and_training_dataset(self):
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Entrenamiento", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        artifact_uri = "s3://biogestor-seed/models/aqua-voice/v1/model.bin"

        url = reverse("model-version-list", args=[model.pk])
        payload = {
            "version_number": 1,
            "artifact_uri": artifact_uri,
            "checksum": CHECKSUM,
            "dataset_usages": [{"dataset_version_id": str(snapshot.pk), "usage_type": "training"}],
        }
        response = self.client.post(url, payload, format="json")

        self.assertEqual(response.status_code, 201, response.content.decode())
        version = model.versions.get(version_number=1)
        self.assertEqual(response.json()["id"], str(version.pk))
        self.assertEqual(version.artifact_uri, artifact_uri)
        self.assertEqual(version.created_by_id, self.admin.pk)
        usage = version.dataset_usages.get()
        self.assertEqual(usage.dataset_version_id, snapshot.pk)
        self.assertEqual(usage.usage_type, "training")

        detail = self.client.get(response["Location"])
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json(), response.json())

        other = Model.objects.create(**{**PAYLOAD, "slug": "otro-modelo"})
        wrong_url = reverse("model-version-detail", args=[other.pk, version.pk])
        self.assert_problem(self.client.get(wrong_url), 404)

        duplicate = self.client.post(url, payload, format="json")
        self.assert_problem(duplicate, 409)
        self.assertEqual(model.versions.count(), 1)
        self.assertEqual(version.dataset_usages.count(), 1)

    @override_settings(DATASET_VERSION_ALLOWED_S3_BUCKETS={"biogestor-seed"})
    def test_registers_free_text_label_without_number(self):
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Entrenamiento", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="dataset-v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        url = reverse("model-version-list", args=[model.pk])

        response = self.client.post(
            url,
            {
                "version_label": "  revision-diciembre  ",
                "artifact_uri": "https://huggingface.co/example/model",
                "checksum": CHECKSUM,
                "dataset_usages": [
                    {"dataset_version_id": str(snapshot.pk), "usage_type": "training"}
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.content.decode())
        version = model.versions.get()
        self.assertEqual(version.version_number, 1)
        self.assertEqual(version.version_label, "revision-diciembre")
        self.assertEqual(response.json()["version_number"], 1)
        self.assertEqual(response.json()["version_label"], "revision-diciembre")

    @override_settings(DATASET_VERSION_ALLOWED_S3_BUCKETS={"biogestor-seed"})
    def test_accepts_explicit_number_and_label(self):
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Entrenamiento", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="dataset-v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        response = self.client.post(
            reverse("model-version-list", args=[model.pk]),
            {
                "version_number": 7,
                "version_label": "revision-7",
                "artifact_uri": "https://huggingface.co/example/model",
                "checksum": CHECKSUM,
                "dataset_usages": [
                    {"dataset_version_id": str(snapshot.pk), "usage_type": "training"}
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.content.decode())
        version = model.versions.get()
        self.assertEqual(version.version_number, 7)
        self.assertEqual(version.version_label, "revision-7")

    @override_settings(DATASET_VERSION_ALLOWED_S3_BUCKETS={"biogestor-seed"})
    def test_legacy_number_payload_uses_available_label_suffix(self):
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Entrenamiento", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="dataset-v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        url = reverse("model-version-list", args=[model.pk])
        base = {
            "artifact_uri": "https://huggingface.co/example/model",
            "checksum": CHECKSUM,
            "dataset_usages": [{"dataset_version_id": str(snapshot.pk), "usage_type": "training"}],
        }

        first = self.client.post(
            url,
            {**base, "version_number": 1, "version_label": "v7"},
            format="json",
        )
        second = self.client.post(
            url,
            {**base, "version_number": 2, "version_label": "v7_2"},
            format="json",
        )
        derived = self.client.post(
            url,
            {**base, "version_number": 7},
            format="json",
        )

        self.assertEqual(first.status_code, 201, first.content.decode())
        self.assertEqual(second.status_code, 201, second.content.decode())
        self.assertEqual(derived.status_code, 201, derived.content.decode())
        version = model.versions.get(version_number=7)
        self.assertEqual(version.version_label, "v7_3")

    @override_settings(DATASET_VERSION_ALLOWED_S3_BUCKETS={"biogestor-seed"})
    def test_rejects_duplicate_label_and_accepts_it_for_another_model(self):
        model = Model.objects.create(**PAYLOAD)
        other = Model.objects.create(**{**PAYLOAD, "slug": "otro-modelo"})
        dataset = Dataset.objects.create(name="Entrenamiento", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="dataset-v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        payload = {
            "version_label": "revision-diciembre",
            "artifact_uri": "https://huggingface.co/example/model",
            "checksum": CHECKSUM,
            "dataset_usages": [{"dataset_version_id": str(snapshot.pk), "usage_type": "training"}],
        }

        first = self.client.post(
            reverse("model-version-list", args=[model.pk]),
            payload,
            format="json",
        )
        duplicate = self.client.post(
            reverse("model-version-list", args=[model.pk]),
            payload,
            format="json",
        )
        other_response = self.client.post(
            reverse("model-version-list", args=[other.pk]),
            payload,
            format="json",
        )

        self.assertEqual(first.status_code, 201, first.content.decode())
        self.assert_problem(duplicate, 409)
        self.assertEqual(other_response.status_code, 201, other_response.content.decode())
        self.assertEqual(ModelVersion.objects.count(), 2)

    @override_settings(DATASET_VERSION_ALLOWED_S3_BUCKETS={"biogestor-seed"})
    def test_rejects_explicit_duplicate_number_and_label(self):
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Entrenamiento", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="dataset-v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        url = reverse("model-version-list", args=[model.pk])
        base = {
            "artifact_uri": "https://huggingface.co/example/model",
            "checksum": CHECKSUM,
            "dataset_usages": [{"dataset_version_id": str(snapshot.pk), "usage_type": "training"}],
        }

        first = self.client.post(
            url,
            {**base, "version_number": 7, "version_label": "revision-7"},
            format="json",
        )
        duplicate_number = self.client.post(
            url,
            {**base, "version_number": 7, "version_label": "revision-otra"},
            format="json",
        )
        duplicate_label = self.client.post(
            url,
            {**base, "version_number": 8, "version_label": "revision-7"},
            format="json",
        )

        self.assertEqual(first.status_code, 201, first.content.decode())
        self.assert_problem(duplicate_number, 409)
        self.assert_problem(duplicate_label, 409)
        self.assertEqual(ModelVersion.objects.count(), 1)

    @override_settings(DATASET_VERSION_ALLOWED_S3_BUCKETS={"biogestor-seed"})
    def test_rejects_empty_label_and_missing_identifier(self):
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Entrenamiento", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="dataset-v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        url = reverse("model-version-list", args=[model.pk])
        base = {
            "artifact_uri": "https://huggingface.co/example/model",
            "checksum": CHECKSUM,
            "dataset_usages": [{"dataset_version_id": str(snapshot.pk), "usage_type": "training"}],
        }

        for overrides in ({"version_label": "   "}, {}):
            with self.subTest(overrides=overrides):
                response = self.client.post(url, {**base, **overrides}, format="json")
                self.assert_problem(response, 422)

        self.assertFalse(ModelVersion.objects.exists())

    @override_settings(DATASET_VERSION_ALLOWED_S3_BUCKETS={"biogestor-seed"})
    def test_registers_https_artifact_with_optional_checksum(self):
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Entrenamiento", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        url = reverse("model-version-list", args=[model.pk])
        payload = {
            "version_number": 1,
            "artifact_uri": "https://huggingface.co/example/model",
            "checksum": CHECKSUM,
            "dataset_usages": [{"dataset_version_id": str(snapshot.pk), "usage_type": "training"}],
        }

        response = self.client.post(url, payload, format="json")

        self.assertEqual(response.status_code, 201, response.content.decode())
        version = model.versions.get(version_number=1)
        self.assertEqual(version.artifact_uri, "https://huggingface.co/example/model")

        missing_checksum = self.client.post(
            url,
            {key: value for key, value in payload.items() if key != "checksum"}
            | {"version_number": 2, "version_label": "missing-checksum"},
            format="json",
        )
        self.assertEqual(missing_checksum.status_code, 201, missing_checksum.content.decode())
        missing_version = model.versions.get(pk=missing_checksum.json()["id"])
        self.assertIsNone(missing_version.checksum)

        explicit_null = self.client.post(
            url,
            {
                **payload,
                "version_number": 3,
                "version_label": "null-checksum",
                "checksum": None,
            },
            format="json",
        )
        self.assertEqual(explicit_null.status_code, 201, explicit_null.content.decode())
        self.assertIsNone(model.versions.get(pk=explicit_null.json()["id"]).checksum)
        self.assertIsNone(self.client.get(explicit_null["Location"]).json()["checksum"])

    @override_settings(DATASET_VERSION_ALLOWED_S3_BUCKETS={"biogestor-seed"})
    def test_rejects_invalid_checksums_as_field_errors(self):
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Entrenamiento", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="dataset-v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        url = reverse("model-version-list", args=[model.pk])
        invalid_checksums = ("", " ", "A" * 64, "a" * 63, "a" * 65, 123, [])

        for index, checksum in enumerate(invalid_checksums, start=1):
            with self.subTest(checksum=checksum):
                response = self.client.post(
                    url,
                    {
                        "version_number": index,
                        "version_label": f"invalido-{index}",
                        "artifact_uri": f"https://example.org/model/{index}",
                        "checksum": checksum,
                        "dataset_usages": [
                            {
                                "dataset_version_id": str(snapshot.pk),
                                "usage_type": "training",
                            }
                        ],
                    },
                    format="json",
                )

                self.assertEqual(response.status_code, 400)
                self.assertTrue(
                    any(error["field"] == "/checksum" for error in response.json()["errors"])
                )

        mixed = self.client.post(
            url,
            {
                "version_label": "revision",
                "artifact_uri": "http://example.org/model",
                "checksum": "",
                "dataset_usages": [],
            },
            format="json",
        )
        problem = self.assert_problem(mixed, 400)
        self.assertEqual(
            {error["field"] for error in problem["errors"]},
            {"/artifact_uri", "/checksum", "/dataset_usages"},
        )
        self.assertFalse(ModelVersion.objects.exists())

    @override_settings(DATASET_VERSION_ALLOWED_S3_BUCKETS={"biogestor-seed"})
    def test_rejects_invalid_version_without_saving_it(self):
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Entrenamiento", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        url = reverse("model-version-list", args=[model.pk])
        payload = {
            "version_number": 1,
            "artifact_uri": "s3://biogestor-seed/models/aqua-voice/v1/model.bin",
            "checksum": CHECKSUM,
            "dataset_usages": [{"dataset_version_id": str(snapshot.pk), "usage_type": "training"}],
        }

        cases = (
            (
                "/artifact_uri",
                {"artifact_uri": "javascript:alert(1)"},
            ),
            (
                "/version_label",
                {"version_label": "revision\0"},
            ),
            (
                "/dataset_usages",
                {
                    "dataset_usages": [
                        {"dataset_version_id": str(uuid4()), "usage_type": "training"}
                    ]
                },
            ),
            (
                "/dataset_usages/0/usage_type",
                {
                    "dataset_usages": [
                        {"dataset_version_id": str(snapshot.pk), "usage_type": "invalid"}
                    ]
                },
            ),
            (
                "/status",
                {"status": "approved"},
            ),
        )
        for field, changes in cases:
            with self.subTest(field=field):
                response = self.client.post(url, {**payload, **changes}, format="json")
                problem = self.assert_problem(response, 422)
                error = next(error for error in problem["errors"] if error["field"] == field)
                self.assertNotEqual(error["message"], "0")
                self.assertFalse(model.versions.exists())

    @override_settings(DATASET_VERSION_ALLOWED_S3_BUCKETS={"biogestor-seed"})
    def test_rejects_duplicate_and_untrained_dataset_usages(self):
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Entrenamiento", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        url = reverse("model-version-list", args=[model.pk])
        payload = {
            "version_number": 1,
            "artifact_uri": "s3://biogestor-seed/models/aqua-voice/v1/model.bin",
            "checksum": CHECKSUM,
            "dataset_usages": [{"dataset_version_id": str(snapshot.pk), "usage_type": "training"}],
        }

        duplicate = {
            **payload,
            "dataset_usages": [
                {"dataset_version_id": str(snapshot.pk), "usage_type": "training"},
                {"dataset_version_id": str(snapshot.pk), "usage_type": "validation"},
            ],
        }
        no_training = {
            **payload,
            "dataset_usages": [
                {"dataset_version_id": str(snapshot.pk), "usage_type": "validation"}
            ],
        }

        for invalid in (duplicate, no_training):
            with self.subTest(dataset_usages=invalid["dataset_usages"]):
                problem = self.assert_problem(self.client.post(url, invalid, format="json"), 422)
                self.assertIn("/dataset_usages", {error["field"] for error in problem["errors"]})
                self.assertFalse(model.versions.exists())

    def test_rejects_missing_body_and_unknown_model_before_validation(self):
        url = reverse("model-version-list", args=[uuid4()])

        self.assert_problem(self.client.post(url, content_type="application/json"), 404)
        self.assert_problem(
            self.client.post(url, {"version_number": 1}, format="json"),
            404,
        )

        existing_url = reverse("model-version-list", args=[Model.objects.create(**PAYLOAD).pk])
        self.assert_problem(self.client.post(existing_url, content_type="application/json"), 400)

    def test_creates_persists_and_reads_a_model(self):
        self.assertEqual(self.collection, "/api/v1/models/")
        payload = {
            **API_PAYLOAD,
            "description": "Clasificador acústico",
            "owner_id": self.reader.pk,
        }

        response = self.client.post(self.collection, payload, format="json")

        self.assertEqual(response.status_code, 201, response.content.decode())
        body = response.json()
        self.assertEqual(UUID(body["id"]).version, 4)
        model = Model.objects.get(pk=body["id"])
        self.assertEqual(model.slug, payload["slug"])
        self.assertEqual(model.owner_id, self.reader.pk)
        self.assertEqual(model.description, payload["description"])
        self.assertEqual(
            set(body),
            set(payload)
            | {"id", "type_id", "type_name", "subtype_id", "subtype_name", "created_at"},
        )
        self.assertEqual(body["type_id"], str(UNCLASSIFIED_ID))
        self.assertEqual(body["type_name"], "Sin tipo histórico")
        self.assertEqual(body["subtype_name"], "Clasificación")
        self.assertEqual(
            {field: body[field] for field in payload},
            payload,
        )
        self.assertEqual(response["Location"], f"/api/v1/models/{model.pk}/")
        detail = self.client.get(response["Location"])
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json(), body)

    def test_creates_with_new_catalog_contract_and_legacy_type(self):
        detection_id = STATISTICAL_ID
        subtype = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Object detection",
            parent_id=detection_id,
        )
        new_payload = {
            "slug": "detector",
            "name": "Detector",
            "type_id": str(detection_id),
            "subtype_id": str(subtype.pk),
        }

        response = self.client.post(self.collection, new_payload, format="json")

        self.assertEqual(response.status_code, 201, response.content.decode())
        model = Model.objects.get(pk=response.json()["id"])
        self.assertIsNone(model.type)
        self.assertEqual(model.type_entry_id, detection_id)
        self.assertEqual(model.subtype_entry_id, subtype.pk)
        self.assertEqual(response.json()["type_id"], str(detection_id))
        self.assertEqual(response.json()["subtype_id"], str(subtype.pk))

        legacy = self.client.post(
            self.collection,
            {
                "slug": "clasificador",
                "name": "Clasificador",
                "type": "classification",
            },
            format="json",
        )
        self.assertEqual(legacy.status_code, 201, legacy.content.decode())
        self.assertEqual(legacy.json()["type_id"], str(UNCLASSIFIED_ID))
        self.assertEqual(
            legacy.json()["subtype_id"], str(model_subtype_id(UNCLASSIFIED_ID, "classification"))
        )

    def test_creates_and_edits_custom_catalog_type_with_subtype(self):
        custom_type = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_TYPE,
            name="Neural",
        )
        custom_subtype = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Transformer",
            parent=custom_type,
        )
        catalog = self.client.get(
            reverse("catalog-entry-list", args=["model_type"]),
        )
        self.assertEqual(catalog.status_code, 200)
        self.assertIn(str(custom_type.pk), {item["id"] for item in catalog.json()["items"]})

        create = self.client.post(
            self.collection,
            {
                "slug": "modelo-neural",
                "name": "Modelo neural",
                "type_id": str(custom_type.pk),
                "subtype_id": str(custom_subtype.pk),
            },
            format="json",
        )
        self.assertEqual(create.status_code, 201, create.content.decode())
        model = Model.objects.get(pk=create.json()["id"])
        self.assertEqual(model.type_entry_id, custom_type.pk)
        self.assertEqual(model.subtype_entry_id, custom_subtype.pk)
        self.assertIsNone(model.type)
        self.assertEqual(create.json()["type"], None)
        self.assertNotIn("category", create.json())

        update = self.client.patch(
            self.detail_url(model.pk),
            {"description": "Actualizado"},
            format="json",
        )
        self.assertEqual(update.status_code, 200, update.content.decode())
        model.refresh_from_db()
        self.assertEqual(model.type_entry_id, custom_type.pk)
        self.assertEqual(model.subtype_entry_id, custom_subtype.pk)
        self.assertIsNone(model.category)
        self.assertEqual(update.json()["type"], None)

    def test_rejects_invalid_catalog_assignments_and_conflicts(self):
        detection_id = STATISTICAL_ID
        classification_subtype = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Classification subtype",
            parent_id=COMPUTATIONAL_ID,
        )
        dataset_type = CatalogEntry.objects.create(
            category=CatalogEntry.Category.DATASET_TYPE,
            name="Dataset type",
        )
        cases = (
            (
                "/type_id",
                {
                    "slug": "invalid-type",
                    "name": "Invalid type",
                    "type_id": str(dataset_type.pk),
                },
            ),
            (
                "/subtype_id",
                {
                    "slug": "wrong-subtype",
                    "name": "Wrong subtype",
                    "type_id": str(detection_id),
                    "subtype_id": str(classification_subtype.pk),
                },
            ),
            (
                "/type_id",
                {
                    "slug": "conflict",
                    "name": "Conflict",
                    "type": "classification",
                    "type_id": str(model_type_id("detection")),
                },
            ),
        )

        for field, payload in cases:
            with self.subTest(field=field):
                response = self.client.post(self.collection, payload, format="json")
                problem = self.assert_problem(response, 422)
                self.assertIn(field, {error["field"] for error in problem["errors"]})

        self.assertFalse(Model.objects.exists())

    def test_database_rejects_invalid_catalog_assignments(self):
        dataset_type = CatalogEntry.objects.create(
            category=CatalogEntry.Category.DATASET_TYPE,
            name="Dataset type",
        )
        classification = CatalogEntry.objects.get(pk=COMPUTATIONAL_ID)
        detection_id = STATISTICAL_ID
        wrong_subtype = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Classification subtype",
            parent=classification,
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            Model.objects.create(
                slug="invalid-type",
                name="Invalid type",
                type="classification",
                type_entry=dataset_type,
            )

        with self.assertRaises(IntegrityError), transaction.atomic():
            Model.objects.create(
                slug="invalid-subtype",
                name="Invalid subtype",
                type="detection",
                type_entry_id=detection_id,
                subtype_entry=wrong_subtype,
            )

    def test_patch_preserves_historical_inactive_assignments_and_clears_subtype(self):
        classification = CatalogEntry.objects.get(pk=COMPUTATIONAL_ID)
        classification.is_active = False
        classification.save(update_fields=["is_active"])
        subtype = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Historical subtype",
            parent=classification,
            is_active=False,
        )
        model = Model.objects.create(
            **PAYLOAD,
            subtype_entry=subtype,
            category="statistical",
            description="Original",
        )

        response = self.client.patch(
            self.detail_url(model.pk),
            {"description": "Actualizada"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        model.refresh_from_db()
        self.assertEqual(model.type_entry_id, COMPUTATIONAL_ID)
        self.assertEqual(model.subtype_entry_id, subtype.pk)
        self.assertEqual(model.description, "Actualizada")

        clear = self.client.patch(
            self.detail_url(model.pk),
            {"subtype_id": None},
            format="json",
        )
        self.assertEqual(clear.status_code, 200, clear.content.decode())
        model.refresh_from_db()
        self.assertIsNone(model.subtype_entry_id)

    def test_changing_type_requires_compatible_subtype_or_null(self):
        detection_id = STATISTICAL_ID
        classification_subtype = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_SUBTYPE,
            name="Classification subtype",
            parent_id=COMPUTATIONAL_ID,
        )
        model = Model.objects.create(**PAYLOAD, subtype_entry=classification_subtype)

        response = self.client.patch(
            self.detail_url(model.pk),
            {"type_id": str(detection_id)},
            format="json",
        )

        self.assertEqual(response.status_code, 422)
        problem = response.json()
        self.assertIn("/subtype_id", {error["field"] for error in problem["errors"]})
        model.refresh_from_db()
        self.assertEqual(model.type_entry_id, COMPUTATIONAL_ID)
        self.assertEqual(model.subtype_entry_id, classification_subtype.pk)

    def test_switches_between_historical_and_custom_types(self):
        custom_type = CatalogEntry.objects.create(
            category=CatalogEntry.Category.MODEL_TYPE,
            name="Neural",
        )
        model = Model.objects.create(**PAYLOAD, category="computational")

        to_custom = self.client.patch(
            self.detail_url(model.pk),
            {"type_id": str(custom_type.pk), "subtype_id": None},
            format="json",
        )
        self.assertEqual(to_custom.status_code, 200, to_custom.content.decode())
        model.refresh_from_db()
        self.assertEqual(model.type_entry_id, custom_type.pk)
        self.assertIsNone(model.type)
        self.assertEqual(to_custom.json()["type"], None)
        self.assertEqual(model.category, "computational")

        to_historical = self.client.patch(
            self.detail_url(model.pk),
            {"type": "detection"},
            format="json",
        )
        self.assertEqual(to_historical.status_code, 200, to_historical.content.decode())
        model.refresh_from_db()
        self.assertEqual(model.type, "detection")
        self.assertEqual(
            model.type_entry_id,
            UNCLASSIFIED_ID,
        )
        self.assertEqual(to_historical.json()["type"], "detection")
        self.assertEqual(model.category, "computational")

    def test_list_pages_by_creation_time_and_id_without_duplicates(self):
        empty = self.client.get(self.collection)
        self.assertEqual(empty.json(), {"items": [], "next_cursor": None})
        models = [Model.objects.create(**{**PAYLOAD, "slug": f"model-{i}"}) for i in range(3)]
        Model.objects.update(created_at=models[0].created_at)
        ordered_ids = [str(model.pk) for model in sorted(models, key=lambda m: m.pk, reverse=True)]

        first = self.client.get(self.collection, {"limit": 2})
        self.assertEqual(first.status_code, 200)
        data = first.json()
        self.assertEqual([item["id"] for item in data["items"]], ordered_ids[:2])
        second = self.client.get(self.collection, {"limit": 2, "cursor": data["next_cursor"]})
        self.assertEqual(second.status_code, 200)
        self.assertEqual([item["id"] for item in second.json()["items"]], ordered_ids[2:])
        self.assertIsNone(second.json()["next_cursor"])

    def test_patch_updates_fields_and_preserves_unspecified_values(self):
        model = Model.objects.create(
            **PAYLOAD, owner=self.reader, category="computational", description="Original"
        )

        response = self.client.patch(
            self.detail_url(model.pk),
            {"name": "AquaVoice revisado", "owner_id": None},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(response.json()["description"], "Original")
        self.assertNotIn("category", response.json())
        self.assertNotIn("owner_id", response.json())
        model.refresh_from_db()
        self.assertEqual(model.name, "AquaVoice revisado")
        self.assertEqual(model.slug, PAYLOAD["slug"])
        self.assertIsNone(model.owner_id)

    def test_put_replaces_metadata_and_resets_unspecified_optional_fields(self):
        model = Model.objects.create(
            **PAYLOAD, owner=self.reader, category="computational", description="Original"
        )
        replacement = {**API_PAYLOAD, "name": "Recuento", "type": "detection"}
        created_at = model.created_at.astimezone(UTC).isoformat(timespec="milliseconds")

        response = self.client.put(self.detail_url(model.pk), replacement, format="json")

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(
            response.json(),
            {
                **replacement,
                "type_id": str(COMPUTATIONAL_ID),
                "type_name": "Computacional",
                "subtype_id": str(model_subtype_id(COMPUTATIONAL_ID, "detection")),
                "subtype_name": "Detección",
                "id": str(model.pk),
                "created_at": created_at.replace("+00:00", "Z"),
            },
        )
        model.refresh_from_db()
        self.assertEqual(model.type, "detection")
        self.assertIsNone(model.owner_id)
        self.assertEqual(model.category, "computational")
        self.assertIsNone(model.description)

    def test_rejects_incomplete_put_and_slug_changes(self):
        model = Model.objects.create(**PAYLOAD)
        url = self.detail_url(model.pk)

        self.assert_problem(self.client.put(url, {"name": "Recuento"}, format="json"), 422)
        self.assert_problem(self.client.patch(url, {"slug": "otro"}, format="json"), 422)

        model.refresh_from_db()
        self.assertEqual(model.slug, PAYLOAD["slug"])
        self.assertEqual(model.name, PAYLOAD["name"])

    def test_deletes_model_without_versions(self):
        model = Model.objects.create(**PAYLOAD)
        url = self.detail_url(model.pk)

        response = self.client.delete(url)

        self.assertEqual(response.status_code, 204, response.content.decode())
        self.assertEqual(response.content, b"")
        self.assertFalse(Model.objects.filter(pk=model.pk).exists())
        self.assert_problem(self.client.get(url), 404)

    def test_protects_a_model_linked_to_a_dataset_version(self):
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Muestras acústicas", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="v1",
            storage_uri="s3://biogestor-data/tilapia/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        with transaction.atomic():
            version = ModelVersion.objects.create(
                model=model,
                version_number=1,
                version_label="v1",
                artifact_uri="s3://biogestor-data/models/aqua-voice/v1/model.bin",
                status_entry_id=MODEL_STATUS_IDS["experimental"],
                checksum=CHECKSUM,
                created_by=self.admin,
            )
            usage = ModelVersionDatasetVersion.objects.create(
                model_version=version, dataset_version=snapshot, usage_type="training"
            )

        self.assert_problem(self.client.delete(self.detail_url(model.pk)), 409)
        self.assert_problem(
            self.client.delete(reverse("model-version-detail", args=[model.pk, version.pk])),
            409,
        )
        snapshot_url = reverse("dataset-version-detail", args=[dataset.pk, snapshot.pk])
        self.assertTrue(self.client.get(snapshot_url).json()["has_links"])
        versions = self.client.get(reverse("dataset-version-list", args=[dataset.pk])).json()
        self.assertTrue(versions["items"][0]["has_links"])
        self.assert_problem(self.client.delete(snapshot_url), 409)

        self.assertEqual(list(version.dataset_versions.all()), [snapshot])
        self.assertTrue(Model.objects.filter(pk=model.pk).exists())
        self.assertTrue(ModelVersionDatasetVersion.objects.filter(pk=usage.pk).exists())
        with self.assertRaises(ProtectedError):
            snapshot.delete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            ModelVersionDatasetVersion.objects.create(
                model_version=version, dataset_version=snapshot, usage_type="validation"
            )

    def test_deletes_an_unlinked_model_version_without_deleting_the_model(self):
        model = Model.objects.create(**PAYLOAD)
        other = Model.objects.create(**{**PAYLOAD, "slug": "other-model"})
        # Simulate an unlinked historical row inside the test transaction.
        version = ModelVersion.objects.create(
            model=model,
            version_number=1,
            version_label="histórica",
            artifact_uri="https://example.org/modelo",
            status_entry_id=MODEL_STATUS_IDS["experimental"],
            created_by=self.admin,
        )
        url = reverse("model-version-detail", args=[model.pk, version.pk])
        wrong_parent = reverse("model-version-detail", args=[other.pk, version.pk])

        self.assert_problem(self.client.delete(wrong_parent), 404)
        self.authenticate(self.reader)
        self.assert_problem(self.client.delete(url), 403)
        self.authenticate(self.admin)
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assert_problem(self.client.delete(url), 404)
        self.assertFalse(ModelVersion.objects.filter(pk=version.pk).exists())
        self.assertTrue(Model.objects.filter(pk=model.pk).exists())

    def test_rejects_invalid_payloads_without_creating_models(self):
        cases = [
            ("slug", "Aqua Voice"),
            ("slug", "a" * 81),
            ("name", "   "),
            ("name", 24),
            ("name", "a" * 161),
            ("type", "unknown"),
            ("category", "unknown"),
            ("description", "a" * 2001),
            ("owner_id", self.inactive.pk),
            ("owner_id", 2**63 - 1),
            ("id", str(uuid4())),
            ("created_at", "2026-12-09T00:00:00Z"),
            ("unknown_field", "value"),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=str(value)[:20]):
                response = self.client.post(
                    self.collection, {**API_PAYLOAD, field: value}, format="json"
                )
                problem = self.assert_problem(response, 422)
                self.assertIn(f"/{field}", {error["field"] for error in problem["errors"]})
        self.assert_problem(self.client.post(self.collection, [], format="json"), 422)
        self.assertFalse(Model.objects.exists())

    def test_repeated_slug_returns_conflict_without_changing_existing_model(self):
        Model.objects.create(**PAYLOAD)
        payload = {**API_PAYLOAD, "name": "Duplicado"}

        response = self.client.post(self.collection, payload, format="json")

        self.assert_problem(response, 409)
        self.assertEqual(Model.objects.count(), 1)
        self.assertEqual(Model.objects.get().name, PAYLOAD["name"])

    def test_rejects_invalid_json_media_type_paths_and_pagination(self):
        bad_json = self.client.post(self.collection, "{", content_type="application/json")
        self.assert_problem(bad_json, 400)
        unsupported = self.client.post(self.collection, "modelo", content_type="text/plain")
        self.assert_problem(unsupported, 415)
        self.assert_problem(self.client.get(self.detail_url("not-a-uuid")), 400)
        self.assert_problem(self.client.get(self.detail_url(uuid4())), 404)
        for query in ("?limit=0", "?limit=101", "?limit=1&limit=1", "?cursor=falso"):
            with self.subTest(query=query):
                self.assert_problem(self.client.get(f"{self.collection}{query}"), 400)

    def test_requires_active_admin_for_reads_and_writes(self):
        model = Model.objects.create(**PAYLOAD)
        url = self.detail_url(model.pk)

        self.client.credentials()
        self.assert_problem(self.client.get(self.collection), 401)
        invalid_token = "invalid.jwt.token"
        expired = AccessToken.for_user(self.admin.account)
        expired.set_exp(lifetime=-timedelta(seconds=1))
        for token in (invalid_token, expired, AccessToken.for_user(self.inactive.account)):
            with self.subTest(account_token=type(token).__name__):
                self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
                response = self.client.get(url)
                self.assert_problem(response, 401)
                self.assertIn("Bearer", response["WWW-Authenticate"])

        self.authenticate(self.reader)
        for request in (
            (self.client.get, self.collection),
            (self.client.get, url),
            (self.client.post, self.collection, PAYLOAD),
            (self.client.put, url, PAYLOAD),
            (self.client.patch, url, {"name": "Cambio"}),
            (self.client.delete, url),
        ):
            method, path, *body = request
            with self.subTest(method=method.__name__, path=path):
                response = method(path, *body, format="json") if body else method(path)
                self.assert_problem(response, 403)
        model.refresh_from_db()
        self.assertEqual(model.name, PAYLOAD["name"])

    def create_snapshot(self, dataset, number):
        return DatasetVersion.objects.create(
            dataset=dataset,
            version_number=number,
            version_label=f"v{number}",
            storage_uri=f"s3://biogestor-seed/datasets/{dataset.pk}/v{number}/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )

    def create_linked_version(self, model, number, usages, **fields):
        fields.setdefault("version_label", f"v{number}")
        fields.setdefault("status_entry_id", MODEL_STATUS_IDS[fields.get("status", "experimental")])
        with transaction.atomic():
            version = ModelVersion.objects.create(
                model=model,
                version_number=number,
                artifact_uri=f"s3://biogestor-seed/models/{model.slug}/v{number}/model.bin",
                checksum=CHECKSUM,
                created_by=self.admin,
                **fields,
            )
            for snapshot, usage_type in usages:
                ModelVersionDatasetVersion.objects.create(
                    model_version=version, dataset_version=snapshot, usage_type=usage_type
                )
        return version

    def linked_models_url(self, dataset_id):
        return reverse("dataset-linked-model-list", args=[dataset_id])

    def test_lists_model_versions_that_use_the_dataset(self):
        dataset = Dataset.objects.create(name="Audios de prueba", type=Dataset.DatasetType.AUDIO)
        other_dataset = Dataset.objects.create(name="Otros audios", type=Dataset.DatasetType.AUDIO)
        first, second = self.create_snapshot(dataset, 1), self.create_snapshot(dataset, 2)
        second.version_label = "revision-diciembre"
        second.save(update_fields=["version_label"])
        foreign = self.create_snapshot(other_dataset, 1)
        model = Model.objects.create(**PAYLOAD)
        other = Model.objects.create(**{**PAYLOAD, "slug": "otro-modelo", "name": "Otro"})
        linked = self.create_linked_version(
            model,
            1,
            [(second, "test"), (first, "training"), (foreign, "validation")],
            version_label="1.0.0",
            status="approved",
            metrics={"accuracy": 0.943},
        )
        self.create_linked_version(other, 1, [(foreign, "training")])

        response = self.client.get(self.linked_models_url(dataset.pk))

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNone(data["next_cursor"])
        self.assertEqual(len(data["items"]), 1)
        item = data["items"][0]
        self.assertEqual(item["id"], str(linked.pk))
        self.assertEqual(item["version_number"], 1)
        self.assertEqual(item["version_label"], "1.0.0")
        self.assertEqual(item["status"], "approved")
        self.assertNotIn("metrics", item)
        self.assertEqual(item["model"], {"id": str(model.pk), "name": model.name})
        self.assertEqual(
            item["dataset_usages"],
            [
                {
                    "dataset_version_id": str(first.pk),
                    "dataset_version_number": 1,
                    "dataset_version_label": "v1",
                    "usage_type": "training",
                },
                {
                    "dataset_version_id": str(second.pk),
                    "dataset_version_number": 2,
                    "dataset_version_label": "revision-diciembre",
                    "usage_type": "test",
                },
            ],
        )

    def test_lists_no_linked_models_for_an_unused_dataset(self):
        dataset = Dataset.objects.create(name="Sin uso", type=Dataset.DatasetType.AUDIO)
        self.create_snapshot(dataset, 1)

        response = self.client.get(self.linked_models_url(dataset.pk))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"items": [], "next_cursor": None})

    def test_linked_models_pages_without_duplicates(self):
        dataset = Dataset.objects.create(name="Audios de prueba", type=Dataset.DatasetType.AUDIO)
        other_dataset = Dataset.objects.create(name="Otros audios", type=Dataset.DatasetType.AUDIO)
        snapshot = self.create_snapshot(dataset, 1)
        model = Model.objects.create(**PAYLOAD)
        versions = [
            self.create_linked_version(model, number, [(snapshot, "training")])
            for number in range(1, 4)
        ]
        ModelVersion.objects.update(created_at=versions[0].created_at)
        ordered_ids = [str(v.pk) for v in sorted(versions, key=lambda v: v.pk, reverse=True)]
        url = self.linked_models_url(dataset.pk)

        first = self.client.get(url, {"limit": 2})
        self.assertEqual(first.status_code, 200)
        cursor = first.json()["next_cursor"]
        self.assertEqual([item["id"] for item in first.json()["items"]], ordered_ids[:2])
        second = self.client.get(url, {"limit": 2, "cursor": cursor})
        self.assertEqual(second.status_code, 200)
        self.assertEqual([item["id"] for item in second.json()["items"]], ordered_ids[2:])
        self.assertIsNone(second.json()["next_cursor"])

        other_url = self.linked_models_url(other_dataset.pk)
        self.assert_problem(self.client.get(other_url, {"cursor": cursor}), 400)

    def test_linked_models_rejects_unknown_datasets_and_invalid_queries(self):
        dataset = Dataset.objects.create(name="Audios de prueba", type=Dataset.DatasetType.AUDIO)
        url = self.linked_models_url(dataset.pk)

        self.assert_problem(self.client.get(self.linked_models_url(dataset.pk + 1)), 404)
        self.assert_problem(self.client.get(self.linked_models_url("abc")), 400)
        for query in ("?limit=0", "?limit=101", "?cursor=falso", "?status=invalid"):
            with self.subTest(query=query):
                self.assert_problem(self.client.get(f"{url}{query}"), 400)

    def test_linked_models_require_an_active_admin(self):
        dataset = Dataset.objects.create(name="Audios de prueba", type=Dataset.DatasetType.AUDIO)
        url = self.linked_models_url(dataset.pk)

        self.client.credentials()
        self.assert_problem(self.client.get(url), 401)
        self.authenticate(self.inactive)
        self.assert_problem(self.client.get(url), 401)
        self.authenticate(self.reader)
        self.assert_problem(self.client.get(url), 403)


@skipUnless(connection.vendor == "postgresql", "Requires deferred PostgreSQL constraints.")
class ModelVersionTrainingTests(TransactionTestCase):
    def setUp(self):
        super().setUp()
        ensure_administrator_role()
        ensure_model_types()

    def test_cannot_commit_model_version_with_only_validation_data(self):
        author = User.objects.create(name="Investigadora", email="model-author@example.com")
        model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Muestras acústicas", type=Dataset.DatasetType.AUDIO)
        snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="v1",
            storage_uri="s3://biogestor-data/tilapia/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=author,
        )
        version = ModelVersion(
            model=model,
            status_entry_id=MODEL_STATUS_IDS["experimental"],
            version_number=1,
            version_label="v1",
            artifact_uri="s3://biogestor-data/models/aqua-voice/v1/model.bin",
            checksum=CHECKSUM,
            created_by=author,
        )
        usage = ModelVersionDatasetVersion(
            model_version=version, dataset_version=snapshot, usage_type="validation"
        )

        with self.assertRaises(IntegrityError) as caught, transaction.atomic():
            version.save()
            usage.save()

        self.assertEqual(
            caught.exception.__cause__.diag.constraint_name, "ml_model_version_requires_training"
        )
        self.assertIsNotNone(usage.pk, "The validation link must insert before commit is rejected.")
        self.assertFalse(ModelVersion.objects.filter(pk=version.pk).exists())
        self.assertFalse(ModelVersionDatasetVersion.objects.filter(pk=usage.pk).exists())


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL row locking.")
@override_settings(DEBUG=False, DATASET_VERSION_ALLOWED_S3_BUCKETS={"biogestor-seed"})
class ModelVersionConcurrentNumberTests(TransactionTestCase):
    def setUp(self):
        super().setUp()
        ensure_administrator_role()
        ensure_model_types()
        account = get_user_model().objects.create_user(username="concurrent-model-version")
        self.admin = User.objects.create(
            name="Administrador concurrente",
            email="concurrent-model-version@example.com",
            account=account,
        )
        self.model = Model.objects.create(**PAYLOAD)
        dataset = Dataset.objects.create(name="Entrenamiento", type=Dataset.DatasetType.AUDIO)
        self.snapshot = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="dataset-v1",
            storage_uri="s3://biogestor-seed/audio/v1/manifest.json",
            checksum=CHECKSUM,
            created_by=self.admin,
        )
        self.account = account

    def post_version(self, barrier, label):
        connections.close_all()
        try:
            client = APIClient()
            client.force_authenticate(user=self.account)
            barrier.wait()
            return client.post(
                reverse("model-version-list", args=[self.model.pk]),
                {
                    "version_label": label,
                    "artifact_uri": f"https://example.org/{label}",
                    "checksum": CHECKSUM,
                    "dataset_usages": [
                        {
                            "dataset_version_id": str(self.snapshot.pk),
                            "usage_type": "training",
                        }
                    ],
                },
                format="json",
            )
        finally:
            connections.close_all()

    def test_concurrent_label_only_posts_assign_distinct_numbers(self):
        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(
                executor.map(
                    lambda label: self.post_version(barrier, label),
                    ("revision-a", "revision-b"),
                )
            )

        self.assertEqual([response.status_code for response in responses], [201, 201])
        self.assertEqual(
            set(self.model.versions.values_list("version_number", flat=True)),
            {1, 2},
        )
