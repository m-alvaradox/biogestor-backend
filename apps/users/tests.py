"""Tests for the users module."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from .models import User


class UserModelTests(TestCase):
    def test_defaults_to_active_administrator(self):
        user = User(name="Ana Lima", email="ana@example.com")

        user.full_clean()
        user.save()

        saved = User.objects.get(pk=user.pk)
        self.assertEqual(saved.role_id, User.UserRole.ADMINISTRATOR)
        self.assertEqual(saved.status, User.UserStatus.ACTIVE)
        self.assertEqual(str(saved), "Ana Lima <ana@example.com>")

    def test_name_is_required(self):
        with self.assertRaises(ValidationError) as error:
            User(name="").full_clean()

        self.assertIn("name", error.exception.message_dict)

    def test_email_can_be_omitted_on_multiple_profiles(self):
        users = [User(name="Ana Lima"), User(name="Carlos Mora")]
        for user in users:
            user.full_clean()
            user.save()
            user.refresh_from_db()
            self.assertIsNone(user.email)

    def test_only_defined_roles_are_valid(self):
        user = User(name="Carlos", email="carlos@example.com", role_id="data_scientist")

        with self.assertRaises(ValidationError) as error:
            user.full_clean()

        self.assertIn("role", error.exception.message_dict)

    def test_email_is_unique(self):
        User.objects.create(name="A", email="same@example.com")

        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create(name="B", email="same@example.com")
