"""Tests for the matriz_permisos management command."""

import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase

from apps.datasets.models import Dataset

from .models import User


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
        with tempfile.TemporaryDirectory() as carpeta:
            call_command("matriz_permisos", salida=carpeta, base_actual=True, stdout=StringIO())

        self.assertFalse(Dataset.objects.exists())
        self.assertFalse(User.objects.exists())
