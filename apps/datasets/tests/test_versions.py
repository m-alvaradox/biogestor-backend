from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from unittest import skipUnless
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, connections, transaction
from django.test import TransactionTestCase, override_settings
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from apps.users.models import Role, User
from apps.users.testing import ensure_administrator_role

from ..models import Dataset, DatasetVersion

BUCKET = "biogestor-artefactos"
CHECKSUM = "abcdef0123456789" * 4


@override_settings(DEBUG=True, DATASET_VERSION_ALLOWED_S3_BUCKETS=(BUCKET,))
class DatasetVersionTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.dataset = Dataset.objects.create(name="Archivo principal", type=Dataset.DatasetType.CSV)
        cls.other_dataset = Dataset.objects.create(
            name="Archivo secundario", type=Dataset.DatasetType.CSV
        )
        reader_account = get_user_model().objects.create_user(username="version-reader")
        admin_account = get_user_model().objects.create_user(username="version-admin")
        cls.admin = User.objects.create(
            name="Administrador",
            email="version-admin@example.com",
            account=admin_account,
        )
        cls.reader = User.objects.create(
            name="Lector",
            email="version-reader@example.com",
            account=reader_account,
            role=Role.objects.create(code="data_scientist", name="Ciencia de datos"),
        )

    def setUp(self):
        super().setUp()
        self.authenticate_as(self.admin)

    def authenticate_as(self, profile):
        access = AccessToken.for_user(profile.account)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    def versions_url(self, dataset_id, version_id=None):
        collection = f"/api/v1/datasets/{dataset_id}/versions/"
        return collection if version_id is None else f"{collection}{version_id}/"

    def payload(self, dataset, number=3):
        return {
            "version_number": number,
            "storage_uri": f"s3://{BUCKET}/datasets/{dataset.pk}/v{number}/manifest.json",
            "checksum": CHECKSUM,
        }

    def register(self, dataset, number=3, **overrides):
        payload = self.payload(dataset, number)
        for field, value in overrides.items():
            if value is None and field in payload:
                payload.pop(field)
            else:
                payload[field] = value
        return self.client.post(self.versions_url(dataset.pk), payload, format="json")

    def assert_problem(self, response, expected_status, expected_code):
        self.assertEqual(response.status_code, expected_status, response.content.decode())
        self.assertEqual(response["Content-Type"], "application/problem+json")
        problem = response.json()
        self.assertEqual(problem["status"], expected_status)
        self.assertEqual(problem["code"], expected_code)
        self.assertEqual(str(UUID(problem["request_id"])), problem["request_id"])

    @override_settings(DEBUG=False)
    def test_registers_persists_and_reads_a_dataset_version(self):
        response = self.register(self.dataset)

        self.assertEqual(response.status_code, 201, response.content.decode())
        body = response.json()
        version_id = UUID(body["id"])
        self.assertEqual(str(version_id), body["id"])
        self.assertEqual(version_id.version, 4)
        version = DatasetVersion.objects.get(pk=version_id)
        self.assertEqual(version.dataset_id, self.dataset.pk)
        self.assertEqual(version.created_by_id, self.admin.pk)
        self.assertEqual(version.version_number, 3)
        self.assertEqual(version.version_label, "v3")
        self.assertEqual(version.storage_uri, self.payload(self.dataset)["storage_uri"])
        self.assertEqual(version.checksum, CHECKSUM)
        self.assertEqual(version.metadata, {})
        created_at = version.created_at.astimezone(UTC).isoformat(timespec="milliseconds")
        self.assertEqual(
            body,
            {
                **self.payload(self.dataset),
                "version_label": "v3",
                "id": str(version_id),
                "dataset_id": self.dataset.pk,
                "metadata": {},
                "created_by_id": self.admin.pk,
                "created_at": created_at.replace("+00:00", "Z"),
                "has_links": False,
            },
        )
        location = response["Location"]
        self.assertEqual(location, self.versions_url(self.dataset.pk, version_id))
        detail = self.client.get(location)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json(), body)
        self.assertEqual(self.client.patch(location, {}, format="json").status_code, 405)

    @override_settings(DEBUG=False)
    def test_deletes_only_the_requested_unlinked_version_with_permission(self):
        first = self.register(self.dataset, number=1)
        second = self.register(self.dataset, number=2)
        version_id = first.json()["id"]
        url = first["Location"]

        self.assert_problem(
            self.client.delete(self.versions_url(self.other_dataset.pk, version_id)),
            404,
            "NOT_FOUND",
        )
        self.authenticate_as(self.reader)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.authenticate_as(self.admin)
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.delete(url).status_code, 404)
        self.assertFalse(DatasetVersion.objects.filter(pk=version_id).exists())
        self.assertTrue(DatasetVersion.objects.filter(pk=second.json()["id"]).exists())
        self.assertTrue(Dataset.objects.filter(pk=self.dataset.pk).exists())

    def test_accepts_missing_null_and_valid_checksums(self):
        omitted = self.register(
            self.dataset,
            number=1,
            checksum=None,
            version_label="sin-checksum",
        )
        explicit_null = self.client.post(
            self.versions_url(self.dataset.pk),
            {
                "version_number": 2,
                "version_label": "null-checksum",
                "storage_uri": f"s3://{BUCKET}/datasets/{self.dataset.pk}/v2/manifest.json",
                "checksum": None,
            },
            format="json",
        )
        valid = self.register(
            self.dataset,
            number=3,
            version_label="checksum-valido",
            checksum=CHECKSUM,
        )

        self.assertEqual(omitted.status_code, 201, omitted.content.decode())
        self.assertEqual(explicit_null.status_code, 201, explicit_null.content.decode())
        self.assertEqual(valid.status_code, 201, valid.content.decode())
        self.assertIsNone(DatasetVersion.objects.get(pk=omitted.json()["id"]).checksum)
        self.assertIsNone(DatasetVersion.objects.get(pk=explicit_null.json()["id"]).checksum)
        self.assertEqual(DatasetVersion.objects.get(pk=valid.json()["id"]).checksum, CHECKSUM)

        self.assertIsNone(self.client.get(omitted["Location"]).json()["checksum"])
        self.assertIsNone(self.client.get(explicit_null["Location"]).json()["checksum"])
        items = self.client.get(self.versions_url(self.dataset.pk)).json()["items"]
        self.assertEqual(items[0]["checksum"], CHECKSUM)

    def test_rejects_invalid_checksums_as_field_errors(self):
        invalid_checksums = ("", " ", "A" * 64, "a" * 63, "a" * 65, 123, [])

        for index, checksum in enumerate(invalid_checksums, start=1):
            with self.subTest(checksum=checksum):
                response = self.client.post(
                    self.versions_url(self.dataset.pk),
                    {
                        "version_number": index,
                        "version_label": f"invalido-{index}",
                        "storage_uri": f"s3://{BUCKET}/datasets/{self.dataset.pk}/v{index}/manifest.json",
                        "checksum": checksum,
                    },
                    format="json",
                )

                self.assertEqual(response.status_code, 400)
                self.assertTrue(
                    any(error["field"] == "/checksum" for error in response.json()["errors"])
                )

        mixed = self.client.post(
            self.versions_url(self.dataset.pk),
            {"version_label": "revision", "storage_uri": [], "checksum": 123},
            format="json",
        )
        self.assert_problem(mixed, 400, "INVALID_REQUEST")
        self.assertEqual(
            {error["field"] for error in mixed.json()["errors"]}, {"/checksum", "/storage_uri"}
        )
        self.assertFalse(DatasetVersion.objects.exists())

    def test_duplicate_number_conflicts_only_within_the_same_dataset(self):
        metadata = {"file_count": 2, "dimensions": {"rows": 4}}
        first = self.register(self.dataset, metadata=metadata)
        self.assertEqual(first.status_code, 201, first.content.decode())

        duplicate = self.register(self.dataset, metadata={"file_count": 9})
        self.assert_problem(duplicate, 409, "CONFLICT")

        other = self.register(self.other_dataset)
        self.assertEqual(other.status_code, 201, other.content.decode())
        self.assertEqual(DatasetVersion.objects.count(), 2)
        self.assertEqual(DatasetVersion.objects.get(pk=first.json()["id"]).metadata, metadata)

    def test_accepts_https_and_s3_prefix_references(self):
        https = self.register(
            self.dataset,
            number=3,
            storage_uri="https://drive.google.com/file/d/example",
        )
        s3_prefix = self.register(
            self.other_dataset,
            number=4,
            storage_uri=f"s3://{BUCKET}/datasets/{self.other_dataset.pk}/",
        )

        self.assertEqual(https.status_code, 201, https.content.decode())
        self.assertEqual(s3_prefix.status_code, 201, s3_prefix.content.decode())
        self.assertEqual(
            DatasetVersion.objects.get(pk=https.json()["id"]).storage_uri,
            "https://drive.google.com/file/d/example",
        )
        self.assertEqual(
            DatasetVersion.objects.get(pk=s3_prefix.json()["id"]).storage_uri,
            f"s3://{BUCKET}/datasets/{self.other_dataset.pk}/",
        )

    def test_registers_free_text_label_without_number(self):
        response = self.register(
            self.dataset,
            version_number=None,
            version_label="  revision-diciembre  ",
        )

        self.assertEqual(response.status_code, 201, response.content.decode())
        version = DatasetVersion.objects.get(pk=response.json()["id"])
        self.assertEqual(version.version_number, 1)
        self.assertEqual(version.version_label, "revision-diciembre")
        self.assertEqual(response.json()["version_number"], 1)
        self.assertEqual(response.json()["version_label"], "revision-diciembre")

    def test_legacy_number_payload_derives_label(self):
        response = self.register(self.dataset, number=4)

        self.assertEqual(response.status_code, 201, response.content.decode())
        version = DatasetVersion.objects.get(pk=response.json()["id"])
        self.assertEqual(version.version_number, 4)
        self.assertEqual(version.version_label, "v4")

    def test_legacy_number_payload_uses_available_label_suffix(self):
        first = self.register(
            self.dataset,
            number=1,
            version_number=1,
            version_label="v7",
        )
        second = self.register(
            self.dataset,
            number=2,
            version_number=2,
            version_label="v7_2",
        )
        derived = self.register(
            self.dataset,
            number=7,
            version_number=7,
        )

        self.assertEqual(first.status_code, 201, first.content.decode())
        self.assertEqual(second.status_code, 201, second.content.decode())
        self.assertEqual(derived.status_code, 201, derived.content.decode())
        version = DatasetVersion.objects.get(pk=derived.json()["id"])
        self.assertEqual(version.version_number, 7)
        self.assertEqual(version.version_label, "v7_3")

    def test_accepts_explicit_number_and_label(self):
        response = self.register(
            self.dataset,
            number=7,
            version_number=7,
            version_label="revision-7",
        )

        self.assertEqual(response.status_code, 201, response.content.decode())
        version = DatasetVersion.objects.get(pk=response.json()["id"])
        self.assertEqual(version.version_number, 7)
        self.assertEqual(version.version_label, "revision-7")

    def test_rejects_empty_label_and_missing_identifier(self):
        cases = [
            {"version_label": "   "},
            {"version_number": None},
        ]

        for overrides in cases:
            with self.subTest(overrides=overrides):
                response = self.register(self.dataset, **overrides)
                self.assert_problem(response, 422, "VALIDATION_ERROR")

        self.assertFalse(DatasetVersion.objects.exists())

    def test_rejects_duplicate_label_only_within_same_dataset(self):
        first = self.register(
            self.dataset,
            version_number=None,
            version_label="revision-diciembre",
        )
        duplicate = self.register(
            self.dataset,
            version_number=None,
            version_label="revision-diciembre",
        )
        other = self.register(
            self.other_dataset,
            version_number=None,
            version_label="revision-diciembre",
        )

        self.assertEqual(first.status_code, 201, first.content.decode())
        self.assert_problem(duplicate, 409, "CONFLICT")
        self.assertEqual(other.status_code, 201, other.content.decode())
        self.assertEqual(DatasetVersion.objects.count(), 2)

    def test_rejects_explicit_duplicate_number_and_label(self):
        first = self.register(
            self.dataset,
            number=7,
            version_number=7,
            version_label="revision-7",
        )
        duplicate_number = self.register(
            self.dataset,
            number=7,
            version_number=7,
            version_label="revision-otra",
        )
        duplicate_label = self.register(
            self.dataset,
            number=8,
            version_number=8,
            version_label="revision-7",
        )

        self.assertEqual(first.status_code, 201, first.content.decode())
        self.assert_problem(duplicate_number, 409, "CONFLICT")
        self.assert_problem(duplicate_label, 409, "CONFLICT")
        self.assertEqual(DatasetVersion.objects.count(), 1)

    def test_labels_are_case_sensitive_and_long_labels_are_rejected(self):
        lower = self.register(
            self.dataset,
            version_number=None,
            version_label="revision",
        )
        upper = self.register(
            self.dataset,
            version_number=None,
            version_label="Revision",
        )
        too_long = self.register(
            self.dataset,
            version_number=None,
            version_label="a" * 101,
        )

        self.assertEqual(lower.status_code, 201, lower.content.decode())
        self.assertEqual(upper.status_code, 201, upper.content.decode())
        self.assert_problem(too_long, 422, "VALIDATION_ERROR")
        self.assertEqual(DatasetVersion.objects.count(), 2)

    def test_database_enforces_unique_and_positive_version_numbers(self):
        DatasetVersion.objects.create(
            dataset=self.dataset,
            created_by=self.admin,
            version_label="v3",
            **self.payload(self.dataset),
        )
        for payload in [self.payload(self.dataset), self.payload(self.dataset, number=0)]:
            with self.subTest(payload=payload):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    DatasetVersion.objects.create(
                        dataset=self.dataset,
                        created_by=self.admin,
                        version_label=f"v{payload['version_number']}",
                        **payload,
                    )

        DatasetVersion.objects.create(
            dataset=self.other_dataset,
            created_by=self.admin,
            version_label="v3",
            **self.payload(self.other_dataset),
        )
        self.assertEqual(DatasetVersion.objects.count(), 2)

    def test_model_validation_checks_storage_and_metadata_together(self):
        version = DatasetVersion(
            dataset=self.dataset, created_by=self.admin, **self.payload(self.dataset)
        )
        version.version_label = "v3"
        version.full_clean()
        version.storage_uri = "javascript:alert(1)"
        version.metadata = ["manifest"]

        with self.assertRaises(ValidationError) as caught:
            version.full_clean()

        self.assertEqual(set(caught.exception.message_dict), {"storage_uri", "metadata"})

    def test_rejects_invalid_payloads_without_writing_versions(self):
        uri = self.payload(self.dataset)["storage_uri"]
        cases = {
            "versión cero": {"version_number": 0},
            "bucket fuera de la lista": {"storage_uri": uri.replace(BUCKET, "otro-bucket")},
            "bucket con puntos consecutivos": {"storage_uri": uri.replace(BUCKET, "bucket..x")},
            "segmento relativo": {"storage_uri": uri.replace("/v3/", "/v3/../")},
            "referencia con consulta": {"storage_uri": f"{uri}?token=ficticio"},
            "esquema inseguro": {"storage_uri": "javascript:alert(1)"},
            "credenciales HTTPS": {"storage_uri": "https://user:password@example.com/data"},
            "etiqueta con carácter nulo": {"version_label": "revision\0"},
            "checksum inválido": {"checksum": CHECKSUM.upper()},
            "metadata que no es un objeto": {"metadata": ["archivo"]},
            "metadata con carácter nulo": {"metadata": {"paths": ["archivo\0.json"]}},
            "campo asignado por servidor": {"created_by_id": self.reader.pk},
        }
        for case, overrides in cases.items():
            with self.subTest(case=case):
                response = self.register(self.dataset, **overrides)
                expected_status = 400 if case == "checksum inválido" else 422
                expected_code = "INVALID_REQUEST" if expected_status == 400 else "VALIDATION_ERROR"
                self.assert_problem(response, expected_status, expected_code)
        self.assertFalse(DatasetVersion.objects.exists())

    def test_returns_empty_page_and_rejects_missing_or_mismatched_resources(self):
        empty = self.client.get(self.versions_url(self.other_dataset.pk))
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.json(), {"items": [], "next_cursor": None})

        created = self.register(self.dataset)
        self.assertEqual(created.status_code, 201, created.content.decode())
        missing_id = max(self.dataset.pk, self.other_dataset.pk) + 1
        paths = (
            self.versions_url(self.other_dataset.pk, created.json()["id"]),
            self.versions_url(self.dataset.pk, uuid4()),
            self.versions_url(missing_id),
        )
        for path in paths:
            with self.subTest(path=path):
                self.assert_problem(self.client.get(path), 404, "NOT_FOUND")
        create_without_parent = self.client.post(
            self.versions_url(missing_id), self.payload(self.dataset), format="json"
        )
        self.assert_problem(create_without_parent, 404, "NOT_FOUND")

    def test_rejects_malformed_path_and_query_parameters(self):
        for path in (
            self.versions_url("abc"),
            self.versions_url(0),
            self.versions_url(self.dataset.pk, "not-a-uuid"),
            f"{self.versions_url(self.dataset.pk)}?limit=101",
            f"{self.versions_url(self.dataset.pk)}?cursor=not-a-valid-cursor",
        ):
            with self.subTest(path=path):
                self.assert_problem(self.client.get(path), 400, "INVALID_REQUEST")

    def test_rejects_malformed_json_and_unsupported_media_type(self):
        collection = self.versions_url(self.dataset.pk)
        broken_json = self.client.post(collection, "{", content_type="application/json")
        self.assert_problem(broken_json, 400, "INVALID_REQUEST")
        unsupported = self.client.post(collection, "manifest", content_type="text/plain")
        self.assert_problem(unsupported, 415, "UNSUPPORTED_MEDIA_TYPE")

    def test_cursor_breaks_timestamp_ties_and_is_bound_to_the_parent(self):
        versions = [
            DatasetVersion.objects.create(
                dataset=self.dataset,
                created_by=self.admin,
                version_label=f"v{number}",
                **self.payload(self.dataset, number),
            )
            for number in (1, 2, 3)
        ]
        timestamp = datetime(2026, 12, 5, 14, 10, 0, 123456, tzinfo=UTC)
        DatasetVersion.objects.filter(dataset=self.dataset).update(created_at=timestamp)
        DatasetVersion.objects.filter(pk=versions[2].pk).update(
            created_at=timestamp - timedelta(microseconds=1)
        )
        expected = sorted((str(version.pk) for version in versions[:2]), reverse=True)
        expected.append(str(versions[2].pk))

        collection = self.versions_url(self.dataset.pk)
        first = self.client.get(collection, {"limit": 1})
        self.assertEqual(first.status_code, 200, first.content.decode())
        page = first.json()
        initial_cursor = page["next_cursor"]
        self.assertTrue(initial_cursor)
        different_parent = self.client.get(
            self.versions_url(self.other_dataset.pk), {"limit": 1, "cursor": initial_cursor}
        )
        self.assert_problem(different_parent, 400, "INVALID_REQUEST")

        ids = [item["id"] for item in page["items"]]
        for _ in expected[1:]:
            self.assertTrue(page["next_cursor"])
            response = self.client.get(collection, {"limit": 1, "cursor": page["next_cursor"]})
            self.assertEqual(response.status_code, 200, response.content.decode())
            page = response.json()
            self.assertEqual(len(page["items"]), 1)
            ids.append(page["items"][0]["id"])
        self.assertEqual(ids, expected)
        self.assertIsNone(page["next_cursor"])

    def test_requires_jwt_and_limits_registration_to_administrators(self):
        collection = self.versions_url(self.dataset.pk)
        self.client.credentials()
        unauthorized = self.client.get(collection)
        self.assert_problem(unauthorized, 401, "UNAUTHENTICATED")
        self.assertTrue(unauthorized["WWW-Authenticate"].startswith("Bearer"))

        self.client.credentials(HTTP_AUTHORIZATION="Bearer invalid-token")
        self.assert_problem(self.client.get(collection), 401, "UNAUTHENTICATED")

        # data_scientist has no entry in the permission matrix: it can neither read nor register.
        self.authenticate_as(self.reader)
        self.assert_problem(self.client.get(collection), 403, "FORBIDDEN")
        self.assert_problem(self.register(self.dataset), 403, "FORBIDDEN")
        self.assertFalse(DatasetVersion.objects.exists())

    def test_legacy_catalog_keeps_its_contract_and_protects_versioned_datasets(self):
        created = self.register(self.dataset)
        self.assertEqual(created.status_code, 201, created.content.decode())

        listing = self.client.get("/api/v1/datasets/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(set(listing.json()), {"count", "next", "previous", "results"})
        self.assertEqual(listing.json()["count"], 2)

        legacy_detail = f"/api/v1/datasets/{self.dataset.pk}/"
        update = self.client.patch(legacy_detail, {"name": "Archivo revisado"}, format="json")
        self.assertEqual(update.status_code, 200, update.content.decode())
        self.assertEqual(self.client.get(created["Location"]).json(), created.json())

        self.assertEqual(self.client.delete(legacy_detail).status_code, 409)
        self.assertTrue(Dataset.objects.filter(pk=self.dataset.pk).exists())
        self.assertTrue(DatasetVersion.objects.filter(pk=created.json()["id"]).exists())
        self.assertEqual(
            self.client.delete(f"/api/v1/datasets/{self.other_dataset.pk}/").status_code, 204
        )


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL row locking.")
@override_settings(DEBUG=True, DATASET_VERSION_ALLOWED_S3_BUCKETS=(BUCKET,))
class DatasetVersionConcurrentNumberTests(TransactionTestCase):
    def setUp(self):
        super().setUp()
        ensure_administrator_role()
        account = get_user_model().objects.create_user(username="concurrent-dataset-version")
        self.profile = User.objects.create(
            name="Administrador concurrente",
            email="concurrent-dataset-version@example.com",
            account=account,
        )
        self.dataset = Dataset.objects.create(name="Concurrente", type=Dataset.DatasetType.AUDIO)
        self.account = account

    def post_version(self, barrier, label):
        connections.close_all()
        try:
            client = APIClient()
            client.force_authenticate(user=self.account)
            barrier.wait()
            return client.post(
                f"/api/v1/datasets/{self.dataset.pk}/versions/",
                {
                    "version_label": label,
                    "storage_uri": f"https://example.org/{label}",
                    "checksum": CHECKSUM,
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
            set(DatasetVersion.objects.values_list("version_number", flat=True)),
            {1, 2},
        )
