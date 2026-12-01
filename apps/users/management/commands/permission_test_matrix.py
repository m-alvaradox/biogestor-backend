"""Run the permission test matrix against the system and write the report."""

import logging
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.datasets.models import Dataset
from apps.users.models import Role, User
from apps.users.permission_matrix import ACTIONS, INITIAL_MATRIX, RESOURCES, ROLES

ACTION_LABELS = {
    "view": "consultar",
    "create": "crear",
    "update": "actualizar",
    "delete": "eliminar",
    "approve": "aprobar",
}
PASSED = "✅ Pasó"
FAILED = "❌ Falló"


class Command(BaseCommand):
    help = (
        "Prueba el acceso permitido y denegado de cada rol contra los endpoints "
        "y genera la matriz de pruebas de permisos. No deja datos en la base."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--output",
            default=str(Path(settings.BASE_DIR) / "docs" / "matriz_pruebas_permisos.md"),
            help="Archivo Markdown donde se guarda la matriz.",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "Ejecuta este comando con DJANGO_DEBUG activo: el registro de "
                "datasets solo está habilitado en desarrollo."
            )

        missing = set(ROLES) - set(Role.objects.values_list("code", flat=True))
        if missing:
            raise CommandError(
                f"Faltan roles en la base ({', '.join(sorted(missing))}). "
                "Ejecuta migrate o load_permission_matrix."
            )

        request_logger = logging.getLogger("django.request")
        previous_level = request_logger.level
        request_logger.setLevel(logging.ERROR)
        try:
            with transaction.atomic():
                configured = self.configured_matrix()
                cases = self.run_cases()
                transaction.set_rollback(True)
        finally:
            request_logger.setLevel(previous_level)

        output = Path(options["output"])
        self.write_report(output, configured, cases)
        self.print_cases(cases)

        failed = [case for case in cases if case["result"] == FAILED]
        self.stdout.write("")
        self.stdout.write(f"Matriz guardada en: {output}")
        if failed:
            raise CommandError(f"{len(failed)} de {len(cases)} casos fallaron.")
        self.stdout.write(self.style.SUCCESS(f"{len(cases)} de {len(cases)} casos pasaron."))

    # --- Data ----------------------------------------------------------------
    def configured_matrix(self):
        """Permissions currently stored in the database, per role."""
        return {
            role.code: set(role.permissions.values_list("resource", "action"))
            for role in Role.objects.filter(code__in=ROLES)
        }

    def run_cases(self):
        client = APIClient(HTTP_HOST="localhost")
        list_url = reverse("dataset-list")
        dataset = Dataset.objects.create(
            name="Dataset de la matriz de pruebas", type=Dataset.DatasetType.AUDIO
        )
        detail_url = reverse("dataset-detail", args=[dataset.pk])
        payload = {"name": "Dataset creado por la matriz de pruebas", "type": "audio"}

        def token_for(user):
            return str(RefreshToken.for_user(user).access_token)

        def status(method, url, token=None, data=None):
            if token:
                client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
            else:
                client.credentials()
            if data is None:
                return getattr(client, method)(url).status_code
            return getattr(client, method)(url, data, format="json").status_code

        users = {
            code: User.objects.create(
                name=f"Prueba {name}", email=f"matriz.{code}@example.com", role_id=code
            )
            for code, name in ROLES.items()
        }
        tokens = {code: token_for(user) for code, user in users.items()}

        cases = []

        def add(case_id, description, role, request, expected, obtained):
            cases.append(
                {
                    "id": case_id,
                    "description": description,
                    "role": role,
                    "request": request,
                    "expected": expected,
                    "obtained": obtained,
                    "result": PASSED if expected == obtained else FAILED,
                }
            )

        # Authentication (401)
        add("AU-01", "Consultar sin token", "—", "GET /datasets/", 401, status("get", list_url))
        add(
            "AU-02",
            "Ver detalle sin token",
            "—",
            "GET /datasets/<id>/",
            401,
            status("get", detail_url),
        )
        add(
            "AU-03",
            "Crear sin token",
            "—",
            "POST /datasets/",
            401,
            status("post", list_url, data=payload),
        )
        add(
            "AU-04",
            "Consultar con token inválido",
            "—",
            "GET /datasets/",
            401,
            status("get", list_url, token="token-invalido"),
        )
        inactive = User.objects.create(
            name="Prueba inactivo",
            email="matriz.inactivo@example.com",
            role_id="administrator",
            status=User.UserStatus.INACTIVE,
        )
        add(
            "AU-05",
            "Usuario inactivo con token",
            ROLES["administrator"],
            "GET /datasets/",
            401,
            status("get", list_url, token=token_for(inactive)),
        )

        # Authorization by role and operation (allowed / denied)
        number = 0
        for code, name in ROLES.items():
            allowed = INITIAL_MATRIX.get(code, {}).get("datasets", [])
            checks = [
                ("Consultar datasets", "GET /datasets/", "get", list_url, "view", 200, None),
                ("Ver detalle", "GET /datasets/<id>/", "get", detail_url, "view", 200, None),
                ("Crear dataset", "POST /datasets/", "post", list_url, "create", 201, payload),
            ]
            for description, request, method, url, action, ok_status, data in checks:
                number += 1
                expected = ok_status if action in allowed else 403
                obtained = status(method, url, token=tokens[code], data=data)
                add(f"RO-{number:02d}", description, name, request, expected, obtained)

        # Role deactivated by the administrator (403)
        Role.objects.filter(code="data_engineer").update(is_active=False)
        add(
            "RO-16",
            "Consultar con rol desactivado",
            ROLES["data_engineer"],
            "GET /datasets/",
            403,
            status("get", list_url, token=tokens["data_engineer"]),
        )

        return cases

    # --- Output --------------------------------------------------------------
    def write_report(self, path, configured, cases):
        role_names = list(ROLES.values())
        passed = sum(case["result"] == PASSED for case in cases)
        lines = [
            "# Matriz de pruebas de permisos — BioGestor backend",
            "",
            f"Generada el {timezone.localtime():%d/%m/%Y %H:%M} con "
            "`python manage.py permission_test_matrix`.",
            "",
            "El comando entra al sistema con cada rol usando tokens JWT reales, llama a los "
            "endpoints de datasets y compara la respuesta esperada con la obtenida. Los "
            "usuarios y datasets de prueba se crean y se descartan al terminar.",
            "",
            "## 1. Matriz de permisos configurada",
            "",
            "Permisos guardados en la base de datos. ✅ = permitido · ❌ = denegado.",
            "",
            "| Recurso | Operación | " + " | ".join(role_names) + " |",
            "| --- | --- | " + " | ".join("---" for _ in role_names) + " |",
        ]
        for resource in RESOURCES:
            for action in ACTIONS:
                marks = [
                    "✅" if (resource, action) in configured.get(code, set()) else "❌"
                    for code in ROLES
                ]
                lines.append(
                    f"| {resource} | {ACTION_LABELS[action]} | " + " | ".join(marks) + " |"
                )

        lines += [
            "",
            "## 2. Pruebas de acceso permitido y denegado",
            "",
            "Rutas bajo `/api/v1`.",
            "",
            "| ID | Caso | Rol | Petición | Esperado | Obtenido | Resultado |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for case in cases:
            lines.append(
                f"| {case['id']} | {case['description']} | {case['role']} | "
                f"`{case['request']}` | {case['expected']} | {case['obtained']} | "
                f"{case['result']} |"
            )

        lines += [
            "",
            "## 3. Resumen",
            "",
            "| Total | Pasaron | Fallaron |",
            "| --- | --- | --- |",
            f"| {len(cases)} | {passed} | {len(cases) - passed} |",
            "",
        ]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines), encoding="utf-8")

    def print_cases(self, cases):
        self.stdout.write("")
        self.stdout.write(
            f"{'ID':<6} {'Rol':<20} {'Petición':<22} {'Esperado':>8} {'Obtenido':>8}  Resultado"
        )
        self.stdout.write("-" * 80)
        for case in cases:
            result = "PASÓ" if case["result"] == PASSED else "FALLÓ"
            line = (
                f"{case['id']:<6} {case['role']:<20} {case['request']:<22} "
                f"{case['expected']:>8} {case['obtained']:>8}  {result}"
            )
            style = self.style.SUCCESS if result == "PASÓ" else self.style.ERROR
            self.stdout.write(style(line))
