from datetime import date, timedelta

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.catalogs.models import CatalogEntry
from apps.users.models import User
from apps.users.testing import AuthenticatedAPITestCase

from ..models import Dataset


def create_dataset(name, **fields):
    fields.setdefault("type", Dataset.DatasetType.AUDIO)
    return Dataset.objects.create(name=name, **fields)


@override_settings(DEBUG=True)
class DatasetListEndpointTests(AuthenticatedAPITestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("dataset-list")

    def names(self, response):
        return [item["name"] for item in response.json()["results"]]

    def test_returns_empty_page_when_there_are_no_datasets(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"count": 0, "next": None, "previous": None, "results": []},
        )

    def test_uses_catalog_labels_and_retains_an_inactive_historical_type(self):
        type_entry = CatalogEntry.objects.create(category="dataset_type", name="Telemetría")
        status_entry = CatalogEntry.objects.create(category="dataset_status", name="En revisión")
        payload = {
            "name": "Sensores",
            "type_id": str(type_entry.pk),
            "status_id": str(status_entry.pk),
        }
        response = self.client.post(self.url, payload, format="json")
        self.assertEqual(response.status_code, 201, response.content.decode())
        created = response.json()
        self.assertIsNone(created["type"])
        self.assertEqual(created["type_name"], "Telemetría")
        self.assertEqual(created["status_name"], "En revisión")
        self.assertEqual(
            [
                item["id"]
                for item in self.client.get(self.url, {"type_id": type_entry.pk}).json()["results"]
            ],
            [created["id"]],
        )
        type_entry.is_active = False
        type_entry.save(update_fields=["is_active"])
        updated = self.client.patch(
            reverse("dataset-detail", args=[created["id"]]),
            {"name": "Sensores del estanque"},
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.content.decode())
        self.assertEqual(updated.json()["type_id"], str(type_entry.pk))
        self.assertEqual(updated.json()["type_name"], "Telemetría")
        self.assertEqual(self.client.post(self.url, payload, format="json").status_code, 400)

    def test_returns_list_fields_with_owner_summary_or_null(self):
        owner = User.objects.create(name="Ana Pérez", email="ana@example.com")
        with_owner = create_dataset("Cantos de aves", owner=owner)
        without_owner = create_dataset(
            "Fotos de estanques",
            type=Dataset.DatasetType.IMAGE,
            status=Dataset.Status.PROCESSING,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        results = {item["id"]: item for item in response.json()["results"]}
        self.assertEqual(
            set(results[with_owner.id]),
            {
                "id",
                "name",
                "type",
                "type_id",
                "type_name",
                "status",
                "status_id",
                "status_name",
                "owner",
                "created_at",
            },
        )
        self.assertEqual(results[with_owner.id]["owner"], {"id": owner.id, "name": "Ana Pérez"})
        self.assertIsNone(results[without_owner.id]["owner"])
        self.assertEqual(results[without_owner.id]["type"], "image")
        self.assertEqual(results[without_owner.id]["status"], "processing")

    def test_orders_by_newest_first_by_default(self):
        older = create_dataset("Antiguo")
        newer = create_dataset("Reciente")
        Dataset.objects.filter(pk=older.pk).update(created_at=timezone.now() - timedelta(days=1))

        response = self.client.get(self.url)

        self.assertEqual(self.names(response), [newer.name, older.name])

    def test_orders_by_requested_field(self):
        for name in ["Bravo", "Alfa", "Charlie"]:
            create_dataset(name)

        ascending = self.client.get(self.url, {"ordering": "name"})
        descending = self.client.get(self.url, {"ordering": "-name"})

        self.assertEqual(self.names(ascending), ["Alfa", "Bravo", "Charlie"])
        self.assertEqual(self.names(descending), ["Charlie", "Bravo", "Alfa"])

    def test_paginates_ten_results_by_default(self):
        for index in range(12):
            create_dataset(f"Dataset {index}")

        response = self.client.get(self.url)
        body = response.json()

        self.assertEqual(body["count"], 12)
        self.assertEqual(len(body["results"]), 10)
        self.assertIsNotNone(body["next"])
        self.assertIsNone(body["previous"])

    def test_accepts_page_and_page_size(self):
        for index in range(5):
            create_dataset(f"Dataset {index}")

        response = self.client.get(self.url, {"page": 2, "page_size": 2})
        body = response.json()

        self.assertEqual(len(body["results"]), 2)
        self.assertIsNotNone(body["next"])
        self.assertIsNotNone(body["previous"])

    def test_limits_page_size_to_one_hundred(self):
        Dataset.objects.bulk_create(
            Dataset(name=f"Dataset {index}", type=Dataset.DatasetType.CSV) for index in range(101)
        )

        response = self.client.get(self.url, {"page_size": 500})

        self.assertEqual(len(response.json()["results"]), 100)

    def test_returns_404_for_a_page_that_does_not_exist(self):
        create_dataset("Único")

        response = self.client.get(self.url, {"page": 5})

        self.assertEqual(response.status_code, 404)

    def test_searches_name_description_and_species(self):
        create_dataset("Camarón juvenil")
        create_dataset("Audio nocturno", description="Grabación de camarones")
        create_dataset("Muestras", species="Camarón blanco")
        create_dataset("Tilapia")

        response = self.client.get(self.url, {"search": "camar"})

        self.assertEqual(response.json()["count"], 3)
        self.assertNotIn("Tilapia", self.names(response))

    def test_filters_by_type_status_and_owner(self):
        owner = User.objects.create(name="Luis Mora", email="luis@example.com")
        create_dataset("Imagen activa", type=Dataset.DatasetType.IMAGE, owner=owner)
        create_dataset(
            "Imagen archivada",
            type=Dataset.DatasetType.IMAGE,
            status=Dataset.Status.ARCHIVED,
        )
        create_dataset("Audio activo")

        by_type = self.client.get(self.url, {"type": "image"})
        by_status = self.client.get(self.url, {"status": "archived"})
        by_owner = self.client.get(self.url, {"owner": owner.id})

        self.assertEqual(sorted(self.names(by_type)), ["Imagen activa", "Imagen archivada"])
        self.assertEqual(self.names(by_status), ["Imagen archivada"])
        self.assertEqual(self.names(by_owner), ["Imagen activa"])

    def test_rejects_invalid_filter_values(self):
        for params in [{"type": "pdf"}, {"status": "deleted"}, {"owner": "abc"}]:
            with self.subTest(params=params):
                response = self.client.get(self.url, params)

                self.assertEqual(response.status_code, 400)
                self.assertIn(next(iter(params)), response.json())

    def test_is_available_without_authentication(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

    def test_creates_dataset_with_required_fields(self):
        payload = {
            "name": "Nuevo dataset",
            "type": "audio",
        }

        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, 201, response.content.decode())

        body = response.json()
        dataset = Dataset.objects.get(pk=body["id"])

        self.assertEqual(body["name"], "Nuevo dataset")
        self.assertEqual(body["type"], "audio")
        self.assertEqual(body["status"], "active")
        self.assertEqual(body["metadata"], {})
        self.assertEqual(dataset.name, "Nuevo dataset")
        self.assertEqual(dataset.metadata, {})

    def test_creates_dataset_with_metadata_and_storage(self):
        payload = {
            "name": "Grabaciones de camarón",
            "type": "audio",
            "metadata": {
                "species": "Penaeus vannamei",
                "sample_count": 25,
                "validated": True,
                "samples": [1, None, {"depth": 3.5}],
            },
            "species": "Penaeus vannamei",
            "type_metadata": {"sample_rate": 44100},
            "storage": {
                "s3_uri": "s3://biogestor-data/audio/batch-001/",
                "file_format": ".WAV",
                "size_bytes": 4700000,
                "file_count": 25,
            },
        }

        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, 201, response.content.decode())

        dataset = Dataset.objects.get(pk=response.json()["id"])
        self.assertEqual(response.json()["metadata"], payload["metadata"])
        self.assertEqual(dataset.metadata, payload["metadata"])
        self.assertEqual(dataset.species, "Penaeus vannamei")
        self.assertEqual(dataset.type_metadata["sample_rate"], 44100)
        self.assertEqual(
            dataset.s3_uri,
            "s3://biogestor-data/audio/batch-001/",
        )
        self.assertEqual(dataset.file_count, 25)

    def test_creates_typed_dates_without_reinterpreting_legacy_json(self):
        metadata = {
            "capture": "2024-02-29",
            "recorded": "2024-02-29T15:45:37.123456-05:00",
            "legacy": "2024-02-29",
            "nested": {"date": "2024-02-29"},
        }
        types = {"capture": "date", "recorded": "datetime"}
        response = self.client.post(
            self.url,
            {"name": "Fechas", "type": "audio", "metadata": metadata, "metadata_types": types},
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.content.decode())
        dataset = Dataset.objects.get(pk=response.json()["id"])
        detail = self.client.get(reverse("dataset-detail", args=[dataset.pk])).json()
        self.assertEqual(detail["metadata"], metadata)
        self.assertEqual(detail["metadata_types"], types)

    def test_rejects_invalid_temporal_metadata(self):
        for metadata, types in [
            ({"field": "2026-02-29"}, {"field": "date"}),
            ({"field": "20240229"}, {"field": "date"}),
            ({"field": "2024-02-29T15:45"}, {"field": "datetime"}),
            ({"field": "2024-02-29T15:45+05:60"}, {"field": "datetime"}),
            ({"field": "2024-02-29T24:00Z"}, {"field": "datetime"}),
            ({"field": "2024-02-29"}, {"field": "number"}),
            ({"field": None}, {"field": "date"}),
            ({}, {"field": "date"}),
            ({}, []),
        ]:
            with self.subTest(metadata=metadata, types=types):
                response = self.client.post(
                    self.url,
                    {
                        "name": "Fecha inválida",
                        "type": "audio",
                        "metadata": metadata,
                        "metadata_types": types,
                    },
                    format="json",
                )
                self.assertEqual(response.status_code, 400, response.content.decode())
                self.assertIn("metadata_types", response.json())

    def test_creates_dataset_with_https_storage_uri(self):
        response = self.client.post(
            self.url,
            {
                "name": "Dataset externo",
                "type": "other",
                "storage_uri": "https://drive.google.com/file/d/example",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.content.decode())
        body = response.json()
        dataset = Dataset.objects.get(pk=body["id"])
        self.assertEqual(body["storage_uri"], "https://drive.google.com/file/d/example")
        self.assertEqual(body["storage"]["s3_uri"], "https://drive.google.com/file/d/example")
        self.assertEqual(dataset.storage_uri, "https://drive.google.com/file/d/example")
        self.assertEqual(dataset.s3_uri, "https://drive.google.com/file/d/example")

    def test_creates_dataset_with_s3_prefix_using_storage_uri(self):
        response = self.client.post(
            self.url,
            {
                "name": "Dataset S3",
                "type": "audio",
                "storage_uri": "s3://biogestor-data/audio/batch-002/",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.content.decode())
        dataset = Dataset.objects.get(pk=response.json()["id"])
        self.assertEqual(dataset.storage_uri, "s3://biogestor-data/audio/batch-002/")
        self.assertEqual(dataset.s3_uri, dataset.storage_uri)

    def test_accepts_https_ipv4_and_ipv6_hosts(self):
        references = [
            "https://127.0.0.1/data",
            "https://[2001:db8::1]/data",
        ]

        for storage_uri in references:
            with self.subTest(storage_uri=storage_uri):
                response = self.client.post(
                    self.url,
                    {"name": "Referencia IP", "type": "other", "storage_uri": storage_uri},
                    format="json",
                )

                self.assertEqual(response.status_code, 201, response.content.decode())
                dataset = Dataset.objects.get(pk=response.json()["id"])
                self.assertEqual(dataset.storage_uri, storage_uri)

    def test_accepts_https_reference_over_previous_s3_uri_limit(self):
        storage_uri = f"https://example.org/{'a' * 1400}"

        response = self.client.post(
            self.url,
            {"name": "Referencia larga", "type": "other", "storage_uri": storage_uri},
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.content.decode())
        dataset = Dataset.objects.get(pk=response.json()["id"])
        self.assertEqual(dataset.storage_uri, storage_uri)
        self.assertEqual(dataset.s3_uri, storage_uri)
        self.assertEqual(response.json()["storage"]["s3_uri"], storage_uri)

    def test_rejects_reference_over_2048_characters_in_both_formats(self):
        storage_uri = f"https://example.org/{'a' * 2048}"

        flat = self.client.post(
            self.url,
            {"name": "Referencia plana larga", "type": "other", "storage_uri": storage_uri},
            format="json",
        )
        alias = self.client.post(
            self.url,
            {
                "name": "Referencia alias larga",
                "type": "other",
                "storage": {"s3_uri": storage_uri},
            },
            format="json",
        )

        self.assertEqual(flat.status_code, 400)
        self.assertIn("storage_uri", flat.json())
        self.assertEqual(alias.status_code, 400)
        self.assertIn("s3_uri", alias.json()["storage"])
        self.assertEqual(Dataset.objects.count(), 0)

    def test_rejects_conflicting_storage_uri_formats(self):
        response = self.client.post(
            self.url,
            {
                "name": "Referencias distintas",
                "type": "other",
                "storage_uri": "https://example.com/one",
                "storage": {"s3_uri": "https://example.com/two"},
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("storage_uri", response.json())
        self.assertEqual(Dataset.objects.count(), 0)

    def test_patch_rejects_conflicting_storage_uri_formats_without_changes(self):
        dataset = create_dataset(
            "Referencia original",
            storage_uri="https://example.org/original",
            s3_uri="https://example.org/original",
        )

        response = self.client.patch(
            reverse("dataset-detail", args=[dataset.pk]),
            {
                "storage_uri": "https://example.org/one",
                "storage": {"s3_uri": "https://example.org/two"},
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("storage_uri", response.json())
        dataset.refresh_from_db()
        self.assertEqual(dataset.storage_uri, "https://example.org/original")
        self.assertEqual(dataset.s3_uri, dataset.storage_uri)

    def test_rejects_invalid_external_references(self):
        invalid_references = [
            "http://example.com/data",
            "javascript:alert(1)",
            "data:text/plain,test",
            "file:///tmp/data",
            "https:///example.org",
            "https://@example.org/x",
            "https://user:password@example.com/data",
            "https://example.org:65536/x",
            "https://example.org\\data",
            "https://example.org/a b",
            " https://example.org/x ",
            "https:///missing-host",
            "https://999.999.999.999/x",
            "s3://bucket",
            "s3://bucket/key?token=value",
        ]

        for storage_uri in invalid_references:
            with self.subTest(storage_uri=storage_uri):
                count_before = Dataset.objects.count()
                response = self.client.post(
                    self.url,
                    {"name": "Referencia inválida", "type": "other", "storage_uri": storage_uri},
                    format="json",
                )

                self.assertEqual(response.status_code, 400)
                self.assertIn("storage_uri", response.json())
                self.assertEqual(Dataset.objects.count(), count_before)

    def test_patch_accepts_https_reference_over_previous_s3_uri_limit(self):
        dataset = create_dataset("Referencia larga")
        storage_uri = f"https://example.org/{'a' * 1400}"

        response = self.client.patch(
            reverse("dataset-detail", args=[dataset.pk]),
            {"storage": {"s3_uri": storage_uri}},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        dataset.refresh_from_db()
        self.assertEqual(dataset.storage_uri, storage_uri)
        self.assertEqual(dataset.s3_uri, storage_uri)
        self.assertEqual(response.json()["storage"]["s3_uri"], storage_uri)

    def test_patch_rejects_reference_over_2048_characters(self):
        dataset = create_dataset(
            "Referencia larga",
            storage_uri="https://example.org/original",
            s3_uri="https://example.org/original",
        )
        storage_uri = f"https://example.org/{'a' * 2048}"

        response = self.client.patch(
            reverse("dataset-detail", args=[dataset.pk]),
            {"storage_uri": storage_uri},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("storage_uri", response.json())
        dataset.refresh_from_db()
        self.assertEqual(dataset.storage_uri, "https://example.org/original")
        self.assertEqual(dataset.s3_uri, dataset.storage_uri)

    def test_rejects_invalid_metadata_as_a_field_error(self):
        payloads = [
            None,
            [],
            {"": "sin nombre"},
            {"   ": "nombre vacío"},
            {"nested": {"": "sin nombre"}},
        ]

        for metadata in payloads:
            with self.subTest(metadata=metadata):
                response = self.client.post(
                    self.url,
                    {"name": "Metadatos inválidos", "type": "audio", "metadata": metadata},
                    format="json",
                )

                self.assertEqual(response.status_code, 400)
                self.assertIn("metadata", response.json())
                self.assertEqual(Dataset.objects.count(), 0)

    def test_rejects_missing_required_fields(self):
        payloads = [
            ({"name": "Sin tipo"}, "type"),
            ({"type": "audio"}, "name"),
        ]

        for payload, field in payloads:
            with self.subTest(field=field):
                response = self.client.post(self.url, payload, format="json")

                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json())

    def test_rejects_invalid_dataset_type(self):
        response = self.client.post(
            self.url,
            {"name": "Dataset inválido", "type": "pdf"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("type", response.json())

    def test_rejects_future_capture_date(self):
        future_date = (timezone.localdate() + timedelta(days=1)).isoformat()

        response = self.client.post(
            self.url,
            {
                "name": "Dataset futuro",
                "type": "audio",
                "capture_date": future_date,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Dataset.objects.count(), 0)

    def test_rejects_duplicate_s3_uri(self):
        s3_uri = "s3://biogestor-data/audio/duplicate/"
        Dataset.objects.create(
            name="Dataset existente",
            type="audio",
            s3_uri=s3_uri,
        )

        response = self.client.post(
            self.url,
            {
                "name": "Dataset duplicado",
                "type": "audio",
                "storage": {"s3_uri": s3_uri},
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("s3_uri", response.json()["storage"])
        self.assertEqual(Dataset.objects.count(), 1)

        flat = self.client.post(
            self.url,
            {"name": "Dataset duplicado", "type": "audio", "storage_uri": s3_uri},
            format="json",
        )
        self.assertEqual(flat.status_code, 400)
        self.assertIn("storage_uri", flat.json())
        self.assertEqual(Dataset.objects.count(), 1)

    def test_post_is_hidden_when_debug_is_disabled(self):
        with override_settings(DEBUG=False):
            response = self.client.post(
                self.url,
                {"name": "No permitido", "type": "audio"},
                format="json",
            )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(Dataset.objects.count(), 0)

    def test_registered_dataset_is_persisted_and_appears_in_catalog(self):
        owner = User.objects.create(
            name="Investigador S2-05",
            email="investigador-s205@example.com",
        )

        payload = {
            "name": "Dataset integración S2-05",
            "type": "csv",
            "owner": owner.pk,
            "description": "Prueba completa de registro",
            "species": "Penaeus vannamei",
            "type_metadata": {
                "delimiter": ",",
                "encoding": "utf-8",
            },
            "storage": {
                "s3_uri": "s3://biogestor-tests/s2-05/integration/",
                "file_format": ".CSV",
                "size_bytes": 2048,
                "file_count": 1,
            },
        }

        # 1. Registrar mediante POST.
        post_response = self.client.post(
            self.url,
            payload,
            format="json",
        )

        self.assertEqual(
            post_response.status_code,
            201,
            post_response.content.decode(),
        )

        dataset_id = post_response.json()["id"]

        # 2. Comprobar persistencia en PostgreSQL.
        dataset = Dataset.objects.get(pk=dataset_id)

        self.assertEqual(dataset.name, payload["name"])
        self.assertEqual(dataset.type, payload["type"])
        self.assertEqual(dataset.owner_id, owner.pk)
        self.assertEqual(dataset.description, payload["description"])
        self.assertEqual(dataset.species, payload["species"])
        self.assertEqual(dataset.type_metadata, payload["type_metadata"])
        self.assertEqual(
            dataset.s3_uri,
            payload["storage"]["s3_uri"],
        )
        self.assertEqual(dataset.file_format, ".CSV")
        self.assertEqual(dataset.size_bytes, 2048)
        self.assertEqual(dataset.file_count, 1)

        # 3. Comprobar que aparece en el catálogo.
        get_response = self.client.get(self.url)

        self.assertEqual(get_response.status_code, 200)

        results = get_response.json()["results"]
        catalog_dataset = next(
            (item for item in results if item["id"] == dataset_id),
            None,
        )

        self.assertIsNotNone(catalog_dataset)
        self.assertEqual(catalog_dataset["name"], payload["name"])
        self.assertEqual(catalog_dataset["type"], "csv")
        self.assertEqual(catalog_dataset["status"], "active")
        self.assertEqual(
            catalog_dataset["owner"],
            {"id": owner.pk, "name": owner.name},
        )


@override_settings(DEBUG=True)
class DatasetDetailEndpointTests(AuthenticatedAPITestCase):
    def url(self, pk):
        return reverse("dataset-detail", args=[pk])

    def test_returns_each_requested_dataset(self):
        owner = User.objects.create(name="Ana Lima", email="ana@example.com")
        audio = create_dataset(
            "Lote de audio de tilapia 001",
            owner=owner,
            description="Grabaciones de una jornada de muestreo.",
            metadata={
                "species": "Tilapia",
                "sample_count": 1247,
                "validated": True,
                "samples": [1, None, {"depth": 3.5}],
            },
            species="Tilapia (Oreochromis niloticus)",
            farm="Aquamar Norte",
            pool="Piscina A-3",
            capture_date=date(2024, 10, 12),
            type_metadata={"microphone": "Hidrófono DolphinEar DE200", "sample_rate": 44100},
            s3_uri="s3://biogestor-data/tilapia/audio/batch-001/",
            file_format=".WAV",
            size_bytes=4_700_000_000,
            file_count=1247,
        )
        image = create_dataset(
            "Fotos de estanques",
            type=Dataset.DatasetType.IMAGE,
            status=Dataset.Status.ARCHIVED,
            species="Penaeus vannamei",
        )

        audio_body = self.client.get(self.url(audio.pk)).json()
        image_body = self.client.get(self.url(image.pk)).json()

        self.assertEqual(audio_body["id"], audio.pk)
        self.assertEqual(audio_body["name"], "Lote de audio de tilapia 001")
        self.assertEqual(audio_body["owner"], {"id": owner.id, "name": "Ana Lima"})
        self.assertEqual(
            audio_body["description"],
            "Grabaciones de una jornada de muestreo.",
        )
        self.assertEqual(audio_body["metadata"], audio.metadata)
        self.assertEqual(audio_body["storage_uri"], audio.storage_uri)
        self.assertEqual(audio_body["capture_date"], "2024-10-12")
        self.assertEqual(audio_body["type_metadata"]["sample_rate"], 44100)
        self.assertEqual(
            audio_body["storage"],
            {
                "s3_uri": "s3://biogestor-data/tilapia/audio/batch-001/",
                "file_format": ".WAV",
                "size_bytes": 4_700_000_000,
                "file_count": 1247,
            },
        )
        self.assertEqual(image_body["id"], image.pk)
        self.assertEqual(image_body["type"], "image")
        self.assertEqual(image_body["status"], "archived")
        self.assertEqual(image_body["species"], "Penaeus vannamei")

    def test_returns_only_prototype_fields(self):
        dataset = create_dataset("Cantos de aves")

        response = self.client.get(self.url(dataset.pk))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.json()),
            {
                "id",
                "name",
                "type",
                "type_id",
                "type_name",
                "status",
                "status_id",
                "status_name",
                "owner",
                "created_at",
                "description",
                "metadata",
                "metadata_types",
                "storage_uri",
                "species",
                "farm",
                "pool",
                "capture_date",
                "type_metadata",
                "storage",
            },
        )

    def test_includes_every_list_field(self):
        dataset = create_dataset("Cantos de aves")

        list_item = self.client.get(reverse("dataset-list")).json()["results"][0]
        detail = self.client.get(self.url(dataset.pk)).json()

        self.assertLessEqual(set(list_item), set(detail))
        for field in list_item:
            with self.subTest(field=field):
                self.assertEqual(detail[field], list_item[field])

    def test_returns_null_for_empty_optional_fields(self):
        dataset = create_dataset("Solo obligatorios", status=None)

        body = self.client.get(self.url(dataset.pk)).json()

        for field in [
            "status",
            "owner",
            "description",
            "species",
            "farm",
            "pool",
            "capture_date",
            "type_metadata",
        ]:
            with self.subTest(field=field):
                self.assertIsNone(body[field])
        self.assertEqual(body["metadata"], {})
        self.assertEqual(
            body["storage"],
            {"s3_uri": None, "file_format": None, "size_bytes": None, "file_count": None},
        )

    def test_returns_404_for_a_dataset_that_does_not_exist(self):
        response = self.client.get(self.url(999999))

        self.assertEqual(response.status_code, 404)

    def test_is_available_without_authentication(self):
        dataset = create_dataset("Cantos de aves")

        response = self.client.get(self.url(dataset.pk))

        self.assertEqual(response.status_code, 200)

    def test_rejects_post(self):
        dataset = create_dataset("Dataset existente")

        response = self.client.post(self.url(dataset.pk), {})

        self.assertEqual(response.status_code, 405)
        self.assertTrue(Dataset.objects.filter(pk=dataset.pk).exists())

    def test_put_updates_dataset_and_persists_changes(self):
        dataset = create_dataset(
            "Dataset original",
            description="Descripción original",
            species="Tilapia",
        )

        payload = {
            "name": "Dataset actualizado",
            "type": "image",
            "status": "archived",
            "description": "Nueva descripción",
            "species": "Penaeus vannamei",
        }

        response = self.client.put(
            self.url(dataset.pk),
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())

        dataset.refresh_from_db()

        self.assertEqual(dataset.name, "Dataset actualizado")
        self.assertEqual(dataset.type, "image")
        self.assertEqual(dataset.status, "archived")
        self.assertEqual(dataset.description, "Nueva descripción")
        self.assertEqual(dataset.species, "Penaeus vannamei")

    def test_patch_updates_only_sent_fields(self):
        dataset = create_dataset(
            "Dataset original",
            description="Descripción original",
            species="Tilapia",
        )

        response = self.client.patch(
            self.url(dataset.pk),
            {"description": "Descripción modificada"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())

        dataset.refresh_from_db()

        self.assertEqual(dataset.description, "Descripción modificada")
        self.assertEqual(dataset.name, "Dataset original")
        self.assertEqual(dataset.species, "Tilapia")

    def test_patch_preserves_metadata_when_omitted(self):
        metadata = {"species": "Tilapia", "sample_count": 12}
        dataset = create_dataset("Dataset con metadatos", metadata=metadata)

        response = self.client.patch(
            self.url(dataset.pk),
            {"name": "Dataset renombrado"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        dataset.refresh_from_db()
        self.assertEqual(dataset.metadata, metadata)

    def test_patch_types_and_prunes_deleted_metadata_keys_for_legacy_clients(self):
        metadata = {"capture": "2024-02-29", "recorded": "2024-02-29T15:45Z", "legacy": "001"}
        dataset = create_dataset("Dataset con fechas", metadata=metadata)
        response = self.client.patch(
            self.url(dataset.pk),
            {"metadata_types": {"capture": "date", "recorded": "datetime"}},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(response.json()["metadata"], metadata)

        metadata.pop("recorded")
        response = self.client.patch(self.url(dataset.pk), {"metadata": metadata}, format="json")
        self.assertEqual(response.status_code, 200, response.content.decode())
        dataset.refresh_from_db()
        self.assertEqual(dataset.metadata, metadata)
        self.assertEqual(dataset.metadata_types, {"capture": "date"})

    def test_patch_replaces_metadata_and_returns_result(self):
        dataset = create_dataset(
            "Dataset con metadatos",
            metadata={"species": "Tilapia", "obsolete": True},
        )

        replacement = {"species": "Penaeus vannamei", "sample_count": 20}
        response = self.client.patch(
            self.url(dataset.pk),
            {"metadata": replacement},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(response.json()["metadata"], replacement)
        dataset.refresh_from_db()
        self.assertEqual(dataset.metadata, replacement)

    def test_patch_can_empty_metadata(self):
        dataset = create_dataset(
            "Dataset con metadatos",
            metadata={"species": "Tilapia"},
        )

        response = self.client.patch(
            self.url(dataset.pk),
            {"metadata": {}},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(response.json()["metadata"], {})
        dataset.refresh_from_db()
        self.assertEqual(dataset.metadata, {})

    def test_patch_metadata_preserves_description_and_storage_reference(self):
        dataset = create_dataset(
            "Dataset con metadatos",
            description="Descripción conservada",
            s3_uri="s3://biogestor-data/audio/metadata/",
            file_format=".WAV",
            size_bytes=4700000,
            file_count=25,
        )

        response = self.client.patch(
            self.url(dataset.pk),
            {"metadata": {"validated": True}},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        dataset.refresh_from_db()
        self.assertEqual(dataset.description, "Descripción conservada")
        self.assertEqual(dataset.s3_uri, "s3://biogestor-data/audio/metadata/")
        self.assertEqual(dataset.file_format, ".WAV")
        self.assertEqual(dataset.size_bytes, 4700000)
        self.assertEqual(dataset.file_count, 25)

    def test_patch_rejects_invalid_metadata_as_a_field_error(self):
        dataset = create_dataset("Dataset con metadatos", metadata={"valid": True})

        response = self.client.patch(
            self.url(dataset.pk),
            {"metadata": None},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("metadata", response.json())
        dataset.refresh_from_db()
        self.assertEqual(dataset.metadata, {"valid": True})

    def test_patch_can_clear_description(self):
        dataset = create_dataset(
            "Dataset con descripción",
            description="Descripción que será eliminada",
        )

        response = self.client.patch(
            self.url(dataset.pk),
            {"description": None},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())

        dataset.refresh_from_db()
        self.assertIsNone(dataset.description)

    def test_patch_preserves_historical_fields_when_updating_name(self):
        dataset = create_dataset(
            "Dataset original",
            description="Descripción histórica",
            species="Tilapia",
            s3_uri="s3://biogestor-data/audio/historical/",
            file_format=".WAV",
            size_bytes=4_700_000,
            file_count=25,
        )

        response = self.client.patch(
            self.url(dataset.pk),
            {"name": "Dataset renombrado"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())

        dataset.refresh_from_db()
        self.assertEqual(dataset.name, "Dataset renombrado")
        self.assertEqual(dataset.description, "Descripción histórica")
        self.assertEqual(dataset.species, "Tilapia")
        self.assertEqual(dataset.s3_uri, "s3://biogestor-data/audio/historical/")
        self.assertEqual(dataset.file_format, ".WAV")
        self.assertEqual(dataset.size_bytes, 4_700_000)
        self.assertEqual(dataset.file_count, 25)

    def test_patch_preserves_historical_storage_fields_when_updating_reference(self):
        dataset = create_dataset(
            "Dataset con referencia",
            s3_uri="s3://biogestor-data/audio/original/",
            file_format=".WAV",
            size_bytes=4_700_000,
            file_count=25,
        )

        response = self.client.patch(
            self.url(dataset.pk),
            {"storage": {"s3_uri": "s3://biogestor-data/audio/updated/"}},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())

        dataset.refresh_from_db()
        self.assertEqual(dataset.name, "Dataset con referencia")
        self.assertEqual(dataset.s3_uri, "s3://biogestor-data/audio/updated/")
        self.assertEqual(dataset.file_format, ".WAV")
        self.assertEqual(dataset.size_bytes, 4_700_000)
        self.assertEqual(dataset.file_count, 25)

    def test_patch_updates_storage_uri_and_preserves_other_storage_fields(self):
        dataset = create_dataset(
            "Dataset con referencia",
            storage_uri="https://example.com/original",
            s3_uri="https://example.com/original",
            file_format=".CSV",
            size_bytes=1500,
            file_count=8,
        )

        response = self.client.patch(
            self.url(dataset.pk),
            {"storage_uri": "https://drive.google.com/file/d/updated"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        dataset.refresh_from_db()
        self.assertEqual(dataset.storage_uri, "https://drive.google.com/file/d/updated")
        self.assertEqual(dataset.s3_uri, dataset.storage_uri)
        self.assertEqual(dataset.file_format, ".CSV")
        self.assertEqual(dataset.size_bytes, 1500)
        self.assertEqual(dataset.file_count, 8)

    def test_patch_clears_storage_uri_and_preserves_other_storage_fields(self):
        dataset = create_dataset(
            "Dataset con referencia",
            storage_uri="https://example.com/original",
            s3_uri="https://example.com/original",
            file_format=".CSV",
            size_bytes=1500,
            file_count=8,
        )

        response = self.client.patch(
            self.url(dataset.pk),
            {"storage_uri": None},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        dataset.refresh_from_db()
        self.assertIsNone(dataset.storage_uri)
        self.assertIsNone(dataset.s3_uri)
        self.assertEqual(dataset.file_format, ".CSV")
        self.assertEqual(dataset.size_bytes, 1500)
        self.assertEqual(dataset.file_count, 8)

    def test_patch_clears_storage_uri_using_legacy_alias(self):
        dataset = create_dataset(
            "Dataset con referencia",
            storage_uri="https://example.org/original",
            s3_uri="https://example.org/original",
            file_format=".CSV",
            size_bytes=1500,
            file_count=8,
        )

        response = self.client.patch(
            self.url(dataset.pk),
            {"storage": {"s3_uri": None}},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        dataset.refresh_from_db()
        self.assertIsNone(dataset.storage_uri)
        self.assertIsNone(dataset.s3_uri)
        self.assertEqual(dataset.file_format, ".CSV")
        self.assertEqual(dataset.size_bytes, 1500)
        self.assertEqual(dataset.file_count, 8)

    def test_patch_legacy_invalid_reference_by_alias_and_preserves_storage_fields(self):
        dataset = create_dataset(
            "Dataset histórico",
            storage_uri="http://legacy.example/data",
            s3_uri="http://legacy.example/data",
            file_format=".CSV",
            size_bytes=1500,
            file_count=8,
        )

        response = self.client.patch(
            self.url(dataset.pk),
            {"storage": {"s3_uri": "https://example.org/replacement"}},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        dataset.refresh_from_db()
        self.assertEqual(dataset.storage_uri, "https://example.org/replacement")
        self.assertEqual(dataset.s3_uri, dataset.storage_uri)
        self.assertEqual(dataset.file_format, ".CSV")
        self.assertEqual(dataset.size_bytes, 1500)
        self.assertEqual(dataset.file_count, 8)

    def test_patch_rejects_invalid_replacement_for_legacy_reference(self):
        dataset = create_dataset(
            "Dataset histórico",
            storage_uri="http://legacy.example/data",
            s3_uri="http://legacy.example/data",
        )

        response = self.client.patch(
            self.url(dataset.pk),
            {"storage_uri": "javascript:alert(1)"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("storage_uri", response.json())
        dataset.refresh_from_db()
        self.assertEqual(dataset.storage_uri, "http://legacy.example/data")
        self.assertEqual(dataset.s3_uri, dataset.storage_uri)

    def test_patch_preserves_storage_uri_when_omitted(self):
        dataset = create_dataset(
            "Dataset con referencia",
            storage_uri="https://example.com/original",
            s3_uri="https://example.com/original",
        )

        response = self.client.patch(
            self.url(dataset.pk),
            {"name": "Dataset renombrado"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        dataset.refresh_from_db()
        self.assertEqual(dataset.storage_uri, "https://example.com/original")
        self.assertEqual(dataset.s3_uri, dataset.storage_uri)

    def test_patch_rejects_future_capture_date(self):
        dataset = create_dataset("Dataset original")
        future_date = (timezone.localdate() + timedelta(days=1)).isoformat()

        response = self.client.patch(
            self.url(dataset.pk),
            {"capture_date": future_date},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        dataset.refresh_from_db()
        self.assertIsNone(dataset.capture_date)

    def test_patch_rejects_duplicate_s3_uri(self):
        existing_uri = "s3://biogestor-data/existing/"

        Dataset.objects.create(
            name="Dataset existente",
            type="audio",
            s3_uri=existing_uri,
        )

        dataset = create_dataset("Dataset a modificar")

        response = self.client.patch(
            self.url(dataset.pk),
            {"storage": {"s3_uri": existing_uri}},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("s3_uri", response.data["storage"])

        dataset.refresh_from_db()
        self.assertIsNone(dataset.s3_uri)

    def test_patch_accepts_unchanged_s3_uri(self):
        s3_uri = "s3://biogestor-data/audio/unchanged/"
        dataset = create_dataset("Dataset con referencia", s3_uri=s3_uri)

        response = self.client.patch(
            self.url(dataset.pk),
            {"name": "Dataset renombrado", "storage": {"s3_uri": s3_uri}},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        dataset.refresh_from_db()
        self.assertEqual(dataset.name, "Dataset renombrado")
        self.assertEqual(dataset.s3_uri, s3_uri)

    def test_put_accepts_unchanged_s3_uri(self):
        s3_uri = "s3://biogestor-data/audio/put-unchanged/"
        dataset = create_dataset(
            "Dataset original",
            s3_uri=s3_uri,
        )

        payload = {
            "name": "Dataset actualizado",
            "type": "audio",
            "storage": {
                "s3_uri": s3_uri,
            },
        }

        response = self.client.put(
            self.url(dataset.pk),
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())

        dataset.refresh_from_db()

        self.assertEqual(dataset.name, "Dataset actualizado")
        self.assertEqual(dataset.s3_uri, s3_uri)
        self.assertEqual(
            Dataset.objects.filter(s3_uri=s3_uri).count(),
            1,
        )

    def test_delete_removes_dataset_from_database(self):
        dataset = create_dataset("Dataset para eliminar")
        dataset_id = dataset.pk

        response = self.client.delete(self.url(dataset_id))

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Dataset.objects.filter(pk=dataset_id).exists())

    def test_write_methods_are_hidden_when_debug_is_disabled(self):
        dataset = create_dataset("Dataset protegido")

        with override_settings(DEBUG=False):
            put_response = self.client.put(
                self.url(dataset.pk),
                {"name": "Intento de modificación", "type": "audio"},
                format="json",
            )

            patch_response = self.client.patch(
                self.url(dataset.pk),
                {"name": "Intento de modificación"},
                format="json",
            )

            delete_response = self.client.delete(self.url(dataset.pk))

        self.assertEqual(put_response.status_code, 404)
        self.assertEqual(patch_response.status_code, 404)
        self.assertEqual(delete_response.status_code, 404)

        self.assertTrue(Dataset.objects.filter(pk=dataset.pk).exists())
        dataset.refresh_from_db()
        self.assertEqual(dataset.name, "Dataset protegido")
