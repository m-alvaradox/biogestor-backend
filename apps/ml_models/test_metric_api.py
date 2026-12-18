from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.catalogs.models import CatalogEntry
from apps.experiments.models import MetricValue
from apps.experiments.tests import create_experiment, create_references
from apps.users.models import Permission, Role, User

from .models import MetricDefinition


class MetricDefinitionApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.references = create_references()
        cls.role = Role.objects.create(code="metric-editor", name="Editor de métricas")
        cls.account = get_user_model().objects.create_user(username="metric-editor")
        User.objects.create(name="Editor de métricas", account=cls.account, role=cls.role)

    def setUp(self):
        self.client.force_authenticate(self.account)
        self.list_url = reverse("model-metric-list", args=[self.references.model.pk])
        self.payload = {"name": "Exactitud", "key": "accuracy", "data_type": "decimal"}

    def grant(self, *operations):
        self.role.permissions.add(
            *Permission.objects.filter(
                resource="metric_definitions",
                operation__in=operations,
            )
        )

    def detail_url(self, metric):
        return reverse("model-metric-detail", args=[self.references.model.pk, metric.pk])

    def test_creation_validates_duplicate_key_and_returns_location(self):
        self.grant("create", "view")
        payload = {**self.payload, "unit_id": str(self.references.metric.unit_id)}
        created = self.client.post(self.list_url, payload, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["unit_id"], payload["unit_id"])
        self.assertEqual(created.data["model_id"], str(self.references.model.pk))
        self.assertEqual(self.client.get(created["Location"]).status_code, 200)
        duplicate = self.client.post(self.list_url, payload, format="json")
        self.assertEqual(duplicate.status_code, 409, duplicate.data)
        self.assertEqual(duplicate["Content-Type"], "application/problem+json")
        self.assertEqual(self.references.model.metric_definitions.filter(key="accuracy").count(), 1)
        other_url = reverse("model-metric-list", args=[self.references.other_model.pk])
        self.assertEqual(self.client.post(other_url, payload, format="json").status_code, 201)
        wrong_detail = reverse(
            "model-metric-detail", args=[self.references.other_model.pk, created.data["id"]]
        )
        self.assertEqual(self.client.get(wrong_detail).status_code, 404)

    def test_rejects_invalid_keys_types_and_units(self):
        self.grant("create")
        inactive_unit = CatalogEntry.objects.create(
            category="metric_unit", name="Unidad archivada", is_active=False
        )
        for field, value in (
            ("key", "no spaces"),
            ("data_type", "array"),
            ("unit_id", str(self.references.model.type_entry_id)),
            ("unit_id", str(inactive_unit.pk)),
        ):
            with self.subTest(field=field, value=value):
                response = self.client.post(
                    self.list_url, {**self.payload, field: value}, format="json"
                )
                self.assertEqual(response.status_code, 422, response.data)
                self.assertIn(f"/{field}", [error["field"] for error in response.data["errors"]])

    def test_used_definition_retains_meaning_but_can_be_renamed_and_deactivated(self):
        self.grant("view", "update", "delete")
        metric = self.references.metric
        value = MetricValue.objects.create(
            experiment=create_experiment(self.references), metric_definition=metric, value=0.83
        )
        url = self.detail_url(metric)
        for change in ({"key": "new_key"}, {"data_type": "string"}, {"unit_id": None}):
            with self.subTest(change=change):
                self.assertEqual(self.client.patch(url, change, format="json").status_code, 409)
        self.assertEqual(self.client.delete(url).status_code, 409)
        updated = self.client.patch(
            url,
            {"name": "Precisión histórica", "is_active": False, "unit_id": str(metric.unit_id)},
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(self.client.get(self.list_url).data["items"], [])
        history = self.client.get(self.list_url, {"include_inactive": "true"})
        self.assertEqual(history.data["items"][0]["name"], "Precisión histórica")
        value.refresh_from_db()
        self.assertEqual(value.value, 0.83)

    def test_legacy_json_protects_semantic_changes_and_deletion(self):
        self.grant("update", "delete")
        definition = self.references.model.metric_definitions.create(
            name="Resultado histórico", key="historical_score", data_type="decimal"
        )
        url = self.detail_url(definition)
        self.assertEqual(self.client.patch(url, {"key": "changed"}, format="json").status_code, 409)
        self.assertEqual(self.client.delete(url).status_code, 409)

    def test_grants_are_separate_and_unused_definition_can_be_deleted(self):
        url = self.detail_url(self.references.metric)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.list_url).status_code, 401)
        self.client.force_authenticate(self.account)
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
        self.grant("view")
        self.assertEqual(self.client.get(self.list_url).status_code, 200)
        self.assertEqual(
            self.client.post(self.list_url, self.payload, format="json").status_code, 403
        )
        self.assertEqual(self.client.patch(url, {"name": "Nuevo"}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.grant("delete")
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertFalse(MetricDefinition.objects.filter(pk=self.references.metric.pk).exists())
