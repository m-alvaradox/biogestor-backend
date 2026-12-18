from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import DatabaseError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse
from django.utils.timezone import is_aware
from rest_framework.test import APITestCase

from apps.users.models import Role, User

from .models import AuditAction, AuditLog, AuditResource, AuditResult
from .service import record_event


class AuditServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor = User.objects.create(name="Operador de prueba", email="operator@example.com")
        cls.role = Role.objects.create(code="audit_test", name="Rol de prueba")

    def test_records_only_structured_fields_and_keeps_actor(self):
        request_id = uuid4()
        record_event(
            actor=self.actor, action=AuditAction.CREATED, resource=self.role, request_id=request_id
        )

        event = AuditLog.objects.get()
        self.assertEqual(event.actor_id, self.actor.pk)
        self.assertEqual(event.action, AuditAction.CREATED)
        self.assertEqual(event.resource_type, AuditResource.ROLE)
        self.assertEqual(event.resource_id, self.role.pk)
        self.assertEqual(event.result, AuditResult.SUCCESS)
        self.assertEqual(event.request_id, request_id)
        self.assertTrue(is_aware(event.created_at))
        self.assertEqual(
            set(AuditLog.objects.values().get()),
            {
                "id",
                "actor_id",
                "action",
                "resource_type",
                "resource_id",
                "result",
                "request_id",
                "created_at",
            },
        )
        with self.assertRaises(ProtectedError):
            self.actor.delete()

    def test_can_record_denial_without_actor_or_target_id(self):
        event = record_event(
            actor=None,
            action=AuditAction.REVOKED,
            resource_type=AuditResource.INTEGRATION_TOKEN,
            result=AuditResult.DENIED,
        )
        self.assertIsNone(event.actor_id)
        self.assertIsNone(event.resource_id)
        self.assertEqual(event.result, AuditResult.DENIED)

    def test_rejects_unstructured_content_and_missing_success_target(self):
        for arguments in (
            {"action": "arbitrary request body", "resource": self.role},
            {
                "action": AuditAction.UPDATED,
                "resource": self.role,
                "request_id": "untrusted-header",
            },
            {"action": AuditAction.UPDATED, "resource_type": AuditResource.ROLE},
            {"action": AuditAction.UPDATED, "resource": Role(code="new_role")},
        ):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                record_event(actor=self.actor, **arguments)
        self.assertFalse(AuditLog.objects.exists())

    def test_rolled_back_operations_do_not_leave_success_events(self):
        with transaction.atomic():
            record_event(actor=self.actor, action=AuditAction.UPDATED, resource=self.role)
            transaction.set_rollback(True)
        self.assertFalse(AuditLog.objects.exists())

    def test_database_blocks_ordinary_updates_and_deletes(self):
        event = record_event(actor=self.actor, action=AuditAction.UPDATED, resource=self.role)
        queryset = AuditLog.objects.filter(pk=event.pk)
        with (
            self.assertRaisesMessage(DatabaseError, "solo admite inserciones"),
            transaction.atomic(),
        ):
            queryset.update(result=AuditResult.FAILURE)
        with (
            self.assertRaisesMessage(DatabaseError, "solo admite inserciones"),
            transaction.atomic(),
        ):
            queryset.delete()
        self.assertEqual(queryset.get().result, AuditResult.SUCCESS)


class AuditRoleApiTests(APITestCase):
    def test_authorized_role_mutations_persist_an_event_without_payload(self):
        actor = get_user_model().objects.create_superuser(username="audit-superuser")
        profile = User.objects.create(
            name="Operador", email="audit-admin@example.com", account=actor
        )
        self.client.force_authenticate(actor)
        created = self.client.post(
            reverse("role-list"),
            {
                "code": "audit_role",
                "name": "Rol de prueba",
                "description": "Detalle interno",
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        updated = self.client.patch(
            reverse("role-detail", args=["audit_role"]),
            {
                "permissions": ["datasets.view"],
            },
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        events = AuditLog.objects.filter(actor=profile, resource_type=AuditResource.ROLE)
        self.assertCountEqual(
            events.values_list("action", "resource_id"),
            [
                (AuditAction.CREATED, "audit_role"),
                (AuditAction.UPDATED, "audit_role"),
            ],
        )
