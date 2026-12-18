"""S4-02: administration API for catalog labels and organization settings."""

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.datasets.models import Dataset
from apps.ml_models.catalog_defaults import model_subtype_id, model_type_id
from apps.ml_models.models import MODEL_STATUS_IDS, Model
from apps.users.models import Role, User
from apps.users.testing import ensure_administrator_role

from .defaults import dataset_label_id
from .models import CatalogEntry, OrganizationSettings
from .tests import create_model_types

STATISTICAL = model_type_id("statistical")
COMPUTATIONAL = model_type_id("computational")


def create_profile(username, *, superuser=False, role=User.UserRole.ADMINISTRATOR, **fields):
    ensure_administrator_role()
    accounts = get_user_model().objects
    create = accounts.create_superuser if superuser else accounts.create_user
    account = create(username=username, password=None)
    profile = User.objects.create(
        name=username.title(),
        email=f"{username}@example.com",
        role_id=role,
        account=account,
        **fields,
    )
    return account, profile


def detail_url(entry):
    return reverse("catalog-entry-detail", args=[entry.category, entry.pk])


class CatalogAdministrationApiTests(APITestCase):
    def setUp(self):
        create_model_types()
        self.admin, self.admin_profile = create_profile("admin", superuser=True)
        self.member, _ = create_profile("member")
        self.client.force_authenticate(self.admin)
        self.label = CatalogEntry.objects.create(category="dataset_type", name="Hiperespectral")

    def test_retrieves_a_label_of_its_category(self):
        response = self.client.get(detail_url(self.label))

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(response.json()["name"], "Hiperespectral")
        wrong_category = reverse("catalog-entry-detail", args=["model_type", self.label.pk])
        self.assertEqual(self.client.get(wrong_category).status_code, 404)
        unknown_category = reverse("catalog-entry-detail", args=["unknown", self.label.pk])
        self.assertEqual(self.client.get(unknown_category).status_code, 400)

    def test_administrator_renames_reorders_and_deactivates_a_label(self):
        response = self.client.patch(
            detail_url(self.label),
            {"name": "Imagen hiperespectral", "sort_order": 70, "is_active": False},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.label.refresh_from_db()
        self.assertEqual(
            (self.label.name, self.label.sort_order, self.label.is_active),
            ("Imagen hiperespectral", 70, False),
        )
        selector = self.client.get(reverse("catalog-entry-list", args=["dataset_type"]))
        self.assertNotIn(str(self.label.pk), {item["id"] for item in selector.json()["items"]})

    def test_rejects_invalid_and_duplicate_updates(self):
        url = detail_url(self.label)
        for payload in ({}, {"name": "   "}, {"name": "x" * 101}, {"sort_order": "z"}):
            with self.subTest(payload=payload):
                response = self.client.patch(url, payload, format="json")
                self.assertEqual(response.status_code, 422, response.content.decode())

        duplicate = self.client.patch(url, {"name": "Audio"}, format="json")

        self.assertEqual(duplicate.status_code, 409)
        self.label.refresh_from_db()
        self.assertEqual(self.label.name, "Hiperespectral")

    def test_category_cannot_be_changed(self):
        response = self.client.patch(
            detail_url(self.label), {"name": "Lidar", "category": "model_type"}, format="json"
        )

        self.assertEqual(response.status_code, 200)
        self.label.refresh_from_db()
        self.assertEqual(self.label.category, "dataset_type")

    def test_deletes_an_unused_label(self):
        response = self.client.delete(detail_url(self.label))

        self.assertEqual(response.status_code, 204)
        self.assertFalse(CatalogEntry.objects.filter(pk=self.label.pk).exists())

    def test_label_in_use_is_protected_and_can_be_deactivated(self):
        dataset = Dataset.objects.create(name="Camarones", type_entry=self.label)

        response = self.client.delete(detail_url(self.label))

        self.assertEqual(response.status_code, 409)
        self.assertIn("Desactívala", response.json()["detail"])
        self.assertTrue(CatalogEntry.objects.filter(pk=self.label.pk).exists())
        deactivate = self.client.patch(detail_url(self.label), {"is_active": False}, format="json")
        self.assertEqual(deactivate.status_code, 200)
        dataset.refresh_from_db()
        self.assertEqual(dataset.type_entry_id, self.label.pk)

    def test_type_with_subtypes_cannot_be_deleted(self):
        model_type = CatalogEntry.objects.create(category="model_type", name="Neuronal")
        CatalogEntry.objects.create(category="model_subtype", name="CNN", parent=model_type)

        response = self.client.delete(detail_url(model_type))

        self.assertEqual(response.status_code, 409)

    def test_initial_labels_cannot_be_deleted(self):
        for pk in (
            dataset_label_id("dataset_type", "audio"),
            STATISTICAL,
            model_subtype_id(STATISTICAL, "regression"),
            MODEL_STATUS_IDS["approved"],
        ):
            entry = CatalogEntry.objects.get(pk=pk)
            with self.subTest(entry=entry.name):
                response = self.client.delete(detail_url(entry))
                self.assertEqual(response.status_code, 409)
                self.assertTrue(CatalogEntry.objects.filter(pk=pk).exists())

    def test_default_labels_cannot_be_deactivated(self):
        for pk in (dataset_label_id("dataset_status", "active"), MODEL_STATUS_IDS["experimental"]):
            entry = CatalogEntry.objects.get(pk=pk)
            with self.subTest(entry=entry.name):
                response = self.client.patch(detail_url(entry), {"is_active": False}, format="json")
                self.assertEqual(response.status_code, 409)
                entry.refresh_from_db()
                self.assertTrue(entry.is_active)
        archived = CatalogEntry.objects.get(pk=dataset_label_id("dataset_status", "archived"))
        response = self.client.patch(detail_url(archived), {"is_active": False}, format="json")
        self.assertEqual(response.status_code, 200)

    def test_initial_subtype_without_references_keeps_its_parent(self):
        subtype = CatalogEntry.objects.get(pk=model_subtype_id(STATISTICAL, "regression"))
        subtype.name = "Regresión inicial renombrada"
        subtype.save(update_fields=["name"])
        self.assertFalse(Model.objects.filter(subtype_entry=subtype).exists())

        response = self.client.patch(
            detail_url(subtype), {"parent_id": str(COMPUTATIONAL)}, format="json"
        )

        self.assertEqual(response.status_code, 409, response.content.decode())
        subtype.refresh_from_db()
        self.assertEqual(subtype.parent_id, STATISTICAL)

    def test_moves_an_unused_subtype_to_another_active_type(self):
        subtype = CatalogEntry.objects.create(
            category="model_subtype", name="Bayesiano", parent_id=STATISTICAL
        )

        response = self.client.patch(
            detail_url(subtype), {"parent_id": str(COMPUTATIONAL)}, format="json"
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(response.json()["parent_id"], str(COMPUTATIONAL))

    def test_rejects_invalid_parent_changes(self):
        subtype = CatalogEntry.objects.create(
            category="model_subtype", name="Bayesiano", parent_id=STATISTICAL
        )
        inactive_type = CatalogEntry.objects.create(
            category="model_type", name="Retirado", is_active=False
        )
        cases = [
            (self.label, {"parent_id": str(STATISTICAL)}),
            (subtype, {"parent_id": str(inactive_type.pk)}),
            (subtype, {"parent_id": str(self.label.pk)}),
            (subtype, {"parent_id": None}),
        ]
        for entry, payload in cases:
            with self.subTest(entry=entry.name, payload=payload):
                response = self.client.patch(detail_url(entry), payload, format="json")
                self.assertEqual(response.status_code, 422, response.content.decode())

    def test_subtype_in_use_keeps_its_type(self):
        subtype = CatalogEntry.objects.get(pk=model_subtype_id(STATISTICAL, "regression"))
        Model.objects.create(
            slug="biomasa",
            name="Biomasa",
            type_entry_id=STATISTICAL,
            subtype_entry=subtype,
            owner=self.admin_profile,
        )

        response = self.client.patch(
            detail_url(subtype), {"parent_id": str(COMPUTATIONAL)}, format="json"
        )

        self.assertEqual(response.status_code, 409)
        subtype.refresh_from_db()
        self.assertEqual(subtype.parent_id, STATISTICAL)

    def test_only_the_administrator_manages_labels(self):
        self.client.force_authenticate(self.member)

        self.assertEqual(self.client.get(detail_url(self.label)).status_code, 200)
        self.assertEqual(
            self.client.patch(detail_url(self.label), {"name": "X"}, format="json").status_code,
            403,
        )
        self.assertEqual(self.client.delete(detail_url(self.label)).status_code, 403)
        self.assertTrue(CatalogEntry.objects.filter(pk=self.label.pk, name="Hiperespectral"))

    def test_rejects_anonymous_and_inactive_profiles(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.delete(detail_url(self.label)).status_code, 401)

        self.admin_profile.status = User.UserStatus.INACTIVE
        self.admin_profile.save(update_fields=["status"])
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.delete(detail_url(self.label)).status_code, 401)
        self.assertTrue(CatalogEntry.objects.filter(pk=self.label.pk).exists())

    def test_quick_creation_checks_its_specific_permission(self):
        url = reverse("catalog-entry-list", args=["department"])
        self.client.force_authenticate(self.member)

        created = self.client.post(url, {"name": "Acuicultura"}, format="json")

        self.assertEqual(created.status_code, 201, created.content.decode())
        listed = self.client.get(url)
        self.assertIn("Acuicultura", {item["name"] for item in listed.json()["items"]})
        duplicate = self.client.post(url, {"name": "Acuicultura"}, format="json")
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(
            CatalogEntry.objects.filter(category="department", name="Acuicultura").count(), 1
        )
        _, reader = create_profile("reader")
        reader.role = Role.objects.create(code="reader", name="Lector")
        reader.save(update_fields=["role"])
        self.client.force_authenticate(reader.account)
        denied = self.client.post(url, {"name": "Genética"}, format="json")
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(
            denied.json()["detail"],
            "No tienes permiso para crear etiquetas desde los formularios.",
        )


class OrganizationSettingsApiTests(APITestCase):
    url = reverse("organization-settings")

    def setUp(self):
        self.admin, self.admin_profile = create_profile("admin", superuser=True)
        self.client.force_authenticate(self.admin)

    def test_administrator_reads_and_updates_the_organization(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], "BioDynamics")

        updated = self.client.patch(self.url, {"name": "BioDynamics S.A."}, format="json")

        self.assertEqual(updated.status_code, 200, updated.content.decode())
        self.assertEqual(
            updated.json()["updated_by"], {"id": self.admin_profile.pk, "name": "Admin"}
        )
        settings = OrganizationSettings.objects.get()
        self.assertEqual(settings.name, "BioDynamics S.A.")
        self.assertEqual(settings.updated_by, self.admin_profile)

    def test_rejects_invalid_names(self):
        for name in ("", "  ", "x" * 151, None):
            with self.subTest(name=name):
                response = self.client.patch(self.url, {"name": name}, format="json")
                self.assertEqual(response.status_code, 422)
        self.assertEqual(OrganizationSettings.objects.get().name, "BioDynamics")

    def test_recreates_the_missing_row(self):
        OrganizationSettings.objects.all().delete()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], "BioDynamics")

    def test_only_the_administrator_accesses_the_configuration(self):
        member, _ = create_profile("member")
        self.client.force_authenticate(member)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(
            self.client.patch(self.url, {"name": "Otra"}, format="json").status_code, 403
        )

        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.assertEqual(OrganizationSettings.objects.get().name, "BioDynamics")
