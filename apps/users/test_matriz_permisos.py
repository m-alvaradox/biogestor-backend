"""Tests for the matriz_permisos management command."""

import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock
from uuid import uuid4

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, TransactionTestCase
from psycopg import sql

from apps.datasets.models import Dataset

from .models import Role, User


class MatrizPermisosCommandTests(TestCase):
    def test_runs_every_case_and_saves_the_matrix(self):
        out = StringIO()
        with tempfile.TemporaryDirectory() as carpeta:
            call_command("matriz_permisos", salida=carpeta, base_actual=True, stdout=out)
            matriz = (Path(carpeta) / "matriz_pruebas_permisos.md").read_text(encoding="utf-8")

        salida = out.getvalue()
        self.assertIn("40 de 40 casos pasaron.", salida)
        self.assertNotIn("FALLÓ", salida)
        self.assertIn("| AU-01 | — | GET /datasets/ | 401 | 401 | PASÓ |", matriz)
        self.assertIn("| RO-12 | Rol sin permisos | GET /datasets/ | 403 | 403 | PASÓ |", matriz)

    def test_leaves_no_data_behind(self):
        role_codes = set(Role.objects.values_list("code", flat=True))
        with tempfile.TemporaryDirectory() as carpeta:
            call_command("matriz_permisos", salida=carpeta, base_actual=True, stdout=StringIO())

        self.assertFalse(Dataset.objects.exists())
        self.assertFalse(User.objects.exists())
        self.assertEqual(set(Role.objects.values_list("code", flat=True)), role_codes)


class MatrizPermisosPostgreSQLTests(TransactionTestCase):
    def test_creates_and_drops_only_its_own_database(self):
        nombre_original = connection.settings_dict["NAME"]
        original = Dataset.objects.create(name="Dataset existente", type="audio")
        identificador = uuid4()
        nombre_temporal = f"biogestor_matriz_{identificador.hex}"
        salida = StringIO()

        with (
            tempfile.TemporaryDirectory() as carpeta,
            mock.patch(
                "apps.users.management.commands.matriz_permisos.uuid4", return_value=identificador
            ),
        ):
            call_command("matriz_permisos", salida=carpeta, stdout=salida)

        self.assertIn("40 de 40 casos pasaron.", salida.getvalue())
        self.assertEqual(connection.settings_dict["NAME"], nombre_original)
        self.assertTrue(Dataset.objects.filter(pk=original.pk).exists())
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", [nombre_temporal])
            self.assertIsNone(cursor.fetchone())

    def test_aborts_without_dropping_a_database_on_name_collision(self):
        identificador = uuid4()
        nombre_existente = f"biogestor_matriz_{identificador.hex}"
        nombre_sql = sql.Identifier(nombre_existente)

        with connection.creation._nodb_cursor() as cursor:
            cursor.execute(sql.SQL("CREATE DATABASE {}").format(nombre_sql))
            try:
                cursor.execute("SELECT oid FROM pg_database WHERE datname = %s", [nombre_existente])
                base_existente = cursor.fetchone()

                with (
                    mock.patch(
                        "apps.users.management.commands.matriz_permisos.uuid4",
                        return_value=identificador,
                    ),
                    self.assertRaisesMessage(CommandError, "No se pudo crear la base temporal"),
                ):
                    call_command("matriz_permisos", stdout=StringIO())

                cursor.execute("SELECT oid FROM pg_database WHERE datname = %s", [nombre_existente])
                self.assertEqual(cursor.fetchone(), base_existente)
            finally:
                cursor.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(nombre_sql))
