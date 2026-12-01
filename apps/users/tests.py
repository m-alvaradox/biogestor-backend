"""Tests for the users module."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from .models import User


class UserModelTests(TestCase):
    def test_defaults_to_active_user_with_least_privileged_role(self):
        user = User(name="Ana Lima", email="ana@example.com")

        user.full_clean()
        user.save()

        saved = User.objects.get(pk=user.pk)
        self.assertEqual(saved.role_id, "data_scientist")
        self.assertEqual(saved.status, User.UserStatus.ACTIVE)
        self.assertEqual(str(saved), "Ana Lima <ana@example.com>")

    def test_name_and_email_are_required(self):
        with self.assertRaises(ValidationError) as error:
            User(name="", email="").full_clean()

        self.assertIn("name", error.exception.message_dict)
        self.assertIn("email", error.exception.message_dict)

    def test_only_existing_roles_are_valid(self):
        user = User(name="Carlos", email="carlos@example.com", role_id="no_existe")

        with self.assertRaises(ValidationError) as error:
            user.full_clean()

        self.assertIn("role", error.exception.message_dict)

    def test_email_is_unique(self):
        User.objects.create(name="A", email="same@example.com")

        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create(name="B", email="same@example.com")

    def test_password_is_stored_hashed(self):
        user = User(name="Ana", email="ana@example.com")
        user.set_password("Clave-segura-123")

        self.assertNotEqual(user.password, "Clave-segura-123")
        self.assertTrue(user.check_password("Clave-segura-123"))
        self.assertFalse(user.check_password("otra"))

    def test_user_without_password_cannot_log_in(self):
        user = User(name="Ana", email="ana@example.com")

        self.assertFalse(user.check_password(""))

    def test_is_active_depends_on_status(self):
        self.assertTrue(User(status=User.UserStatus.ACTIVE).is_active)
        self.assertFalse(User(status=User.UserStatus.INACTIVE).is_active)
