"""Ejecuta la matriz de pruebas de permisos y la guarda en docs/matriz_pruebas_permisos.md.

Hace peticiones reales a la API con cada tipo de usuario y compara el código HTTP
obtenido con el esperado. Igual que las pruebas, trabaja sobre una base de datos temporal
creada desde las migraciones y la elimina al terminar: no toca la base de desarrollo.

    docker compose exec backend python manage.py matriz_permisos
"""

import logging
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection, transaction
from django.test import override_settings
from django.utils import timezone
from psycopg import sql
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.datasets.models import Dataset, DatasetVersion
from apps.users.models import Permission, Role, User

API = "/api/v1"
BUCKET = "biogestor-matriz"
ROL_SIN_PERMISOS = "researcher"  # Rol sin permisos asignados.
ROL_SOLO_LECTURA = "reader"  # Solo datasets.view, asignado durante la ejecución.
CHECKSUM = "a" * 64
ARCHIVO = "matriz_pruebas_permisos.md"
COLUMNAS = ["ID", "Rol", "Petición", "Esperado", "Obtenido", "Resultado"]


class Command(BaseCommand):
    help = "Ejecuta la matriz de pruebas de permisos y la guarda en docs/."

    def add_arguments(self, parser):
        parser.add_argument(
            "--salida",
            default=str(Path(settings.BASE_DIR) / "docs"),
            help="Carpeta donde se guarda la matriz (por defecto: docs/).",
        )
        parser.add_argument(
            "--base-actual",
            action="store_true",
            help="Usa la base configurada en lugar de una temporal (lo usan las pruebas).",
        )

    def handle(self, *args, **options):
        if options["base_actual"]:
            resultados = self.ejecutar_sin_dejar_datos()
        else:
            resultados = self.ejecutar_en_base_temporal()

        self.mostrar(resultados)
        ruta = self.guardar(resultados, Path(options["salida"]))
        pasaron = sum(r["Resultado"] == "PASÓ" for r in resultados)
        self.stdout.write("")
        self.stdout.write(f"Matriz guardada en: {ruta}")
        resumen = f"{pasaron} de {len(resultados)} casos pasaron."
        if pasaron != len(resultados):
            raise CommandError(resumen)
        self.stdout.write(self.style.SUCCESS(resumen))

    def ejecutar_en_base_temporal(self):
        nombre_original = connection.settings_dict["NAME"]
        nombre_temporal = f"biogestor_matriz_{uuid4().hex}"
        identificador = sql.Identifier(nombre_temporal)

        self.stdout.write("Creando base de datos temporal...")
        with connection.creation._nodb_cursor() as cursor:
            try:
                cursor.execute(sql.SQL("CREATE DATABASE {}").format(identificador))
            except DatabaseError as error:
                raise CommandError(
                    f"No se pudo crear la base temporal {nombre_temporal}."
                ) from error

            try:
                connection.close()
                connection.settings_dict["NAME"] = nombre_temporal
                call_command("migrate", interactive=False, verbosity=0)
                return self.ejecutar_sin_dejar_datos()
            finally:
                try:
                    connection.close()
                finally:
                    connection.settings_dict["NAME"] = nombre_original
                    cursor.execute(sql.SQL("DROP DATABASE {}").format(identificador))

    def ejecutar_sin_dejar_datos(self):
        request_logger = logging.getLogger("django.request")
        nivel_anterior = request_logger.level
        request_logger.setLevel(logging.ERROR)  # Evita los avisos "Forbidden: ..." por caso.
        try:
            with (
                transaction.atomic(),
                override_settings(
                    DEBUG=True,
                    ALLOWED_HOSTS=[*settings.ALLOWED_HOSTS, "testserver"],
                    DATASET_VERSION_ALLOWED_S3_BUCKETS=[BUCKET],
                ),
            ):
                resultados = self.ejecutar_casos()
                transaction.set_rollback(True)
        finally:
            request_logger.setLevel(nivel_anterior)
        return resultados

    # ------------------------------------------------------------------
    # Datos de prueba y casos
    # ------------------------------------------------------------------
    def crear_perfil(self, username, role=User.UserRole.ADMINISTRATOR, **fields):
        email = f"{username}@matriz.local"
        account = get_user_model().objects.create_user(username=username, email=email)
        return User.objects.create(
            name=username, email=email, role_id=role, account=account, **fields
        )

    def token(self, perfil, vencido=False):
        access = AccessToken.for_user(perfil.account)
        if vencido:
            access.set_exp(lifetime=-timedelta(seconds=1))
        return str(access)

    def ejecutar_casos(self):
        for code in (ROL_SIN_PERMISOS, ROL_SOLO_LECTURA):
            Role.objects.get_or_create(
                code=code,
                defaults={"name": f"Matriz: {code} ({uuid4().hex})"},
            )
        # Los permisos se leen de la base en cada petición; el rollback final lo deshace.
        Role.objects.get(code=ROL_SOLO_LECTURA).permissions.set(
            [Permission.objects.get(code="datasets.view")]
        )
        Role.objects.get(code=ROL_SIN_PERMISOS).permissions.clear()
        admin = self.crear_perfil("matriz-admin")
        sin_permisos = self.crear_perfil("matriz-sin-permisos", role=ROL_SIN_PERMISOS)
        lector = self.crear_perfil("matriz-lector", role=ROL_SOLO_LECTURA)
        inactivo = self.crear_perfil("matriz-inactivo", status=User.UserStatus.INACTIVE)

        dataset = Dataset.objects.create(name="Dataset de la matriz", type="audio")
        para_borrar = Dataset.objects.create(name="Dataset para borrar", type="image")
        version = DatasetVersion.objects.create(
            dataset=dataset,
            version_number=1,
            version_label="v1",
            storage_uri=f"s3://{BUCKET}/matriz/v1/data.csv",
            checksum=CHECKSUM,
            created_by=admin,
        )

        t_admin = self.token(admin)
        t_sin = self.token(sin_permisos)
        t_lector = self.token(lector)
        t_vencido = self.token(admin, vencido=True)
        t_inactivo = self.token(inactivo)

        lista, detalle = "/datasets/", f"/datasets/{dataset.pk}/"
        versiones = f"/datasets/{dataset.pk}/versions/"
        una_version = f"{versiones}{version.pk}/"
        nuevo = {"name": "Dataset nuevo", "type": "image"}
        put = {"name": "Editado con PUT", "type": "audio"}
        patch = {"name": "Editado con PATCH"}
        nueva_version = {
            "version_number": 2,
            "storage_uri": f"s3://{BUCKET}/matriz/v2/data.csv",
            "checksum": CHECKSUM,
            "metadata": {},
        }

        # (id, rol, token, método, ruta, ruta mostrada, datos, esperado)
        casos = [
            ("AU-01", "—", None, "GET", lista, "/datasets/", None, 401),
            ("AU-02", "—", None, "GET", detalle, "/datasets/<id>/", None, 401),
            ("AU-03", "—", None, "POST", lista, "/datasets/", nuevo, 401),
            ("AU-04", "—", None, "PUT", detalle, "/datasets/<id>/", put, 401),
            ("AU-05", "—", None, "PATCH", detalle, "/datasets/<id>/", patch, 401),
            ("AU-06", "—", None, "DELETE", detalle, "/datasets/<id>/", None, 401),
            ("AU-07", "—", None, "GET", "/users/", "/users/", None, 401),
            ("AU-08", "—", None, "GET", "/auth/me/", "/auth/me/", None, 401),
            ("AU-09", "—", None, "GET", versiones, "/datasets/<id>/versions/", None, 401),
            ("AU-10", "—", None, "POST", versiones, "/datasets/<id>/versions/", nueva_version, 401),
            ("AU-11", "Token inválido", "token-invalido", "GET", lista, "/datasets/", None, 401),
            ("AU-12", "Token vencido", t_vencido, "GET", lista, "/datasets/", None, 401),
            ("AU-13", "Usuario inactivo", t_inactivo, "GET", lista, "/datasets/", None, 401),
            ("RO-01", "Administrador", t_admin, "GET", lista, "/datasets/", None, 200),
            ("RO-02", "Administrador", t_admin, "GET", detalle, "/datasets/<id>/", None, 200),
            ("RO-03", "Administrador", t_admin, "POST", lista, "/datasets/", nuevo, 201),
            ("RO-04", "Administrador", t_admin, "PUT", detalle, "/datasets/<id>/", put, 200),
            ("RO-05", "Administrador", t_admin, "PATCH", detalle, "/datasets/<id>/", patch, 200),
            (
                "RO-06",
                "Administrador",
                t_admin,
                "DELETE",
                f"/datasets/{para_borrar.pk}/",
                "/datasets/<id>/",
                None,
                204,
            ),
            ("RO-07", "Administrador", t_admin, "GET", "/users/", "/users/", None, 200),
            ("RO-08", "Administrador", t_admin, "GET", "/auth/me/", "/auth/me/", None, 200),
            (
                "RO-09",
                "Administrador",
                t_admin,
                "GET",
                versiones,
                "/datasets/<id>/versions/",
                None,
                200,
            ),
            (
                "RO-10",
                "Administrador",
                t_admin,
                "POST",
                versiones,
                "/datasets/<id>/versions/",
                nueva_version,
                201,
            ),
            (
                "RO-11",
                "Administrador",
                t_admin,
                "GET",
                una_version,
                "/datasets/<id>/versions/<vid>/",
                None,
                200,
            ),
            ("RO-12", "Rol sin permisos", t_sin, "GET", lista, "/datasets/", None, 403),
            ("RO-13", "Rol sin permisos", t_sin, "GET", detalle, "/datasets/<id>/", None, 403),
            ("RO-14", "Rol sin permisos", t_sin, "POST", lista, "/datasets/", nuevo, 403),
            ("RO-15", "Rol sin permisos", t_sin, "PUT", detalle, "/datasets/<id>/", put, 403),
            ("RO-16", "Rol sin permisos", t_sin, "PATCH", detalle, "/datasets/<id>/", patch, 403),
            ("RO-17", "Rol sin permisos", t_sin, "DELETE", detalle, "/datasets/<id>/", None, 403),
            ("RO-18", "Rol sin permisos", t_sin, "GET", "/users/", "/users/", None, 403),
            ("RO-19", "Rol sin permisos", t_sin, "GET", "/auth/me/", "/auth/me/", None, 200),
            (
                "RO-20",
                "Rol sin permisos",
                t_sin,
                "GET",
                versiones,
                "/datasets/<id>/versions/",
                None,
                403,
            ),
            (
                "RO-21",
                "Rol sin permisos",
                t_sin,
                "POST",
                versiones,
                "/datasets/<id>/versions/",
                nueva_version,
                403,
            ),
            ("RO-22", "Rol solo lectura", t_lector, "GET", lista, "/datasets/", None, 200),
            ("RO-23", "Rol solo lectura", t_lector, "GET", detalle, "/datasets/<id>/", None, 200),
            ("RO-24", "Rol solo lectura", t_lector, "POST", lista, "/datasets/", nuevo, 403),
            (
                "RO-25",
                "Rol solo lectura",
                t_lector,
                "PATCH",
                detalle,
                "/datasets/<id>/",
                patch,
                403,
            ),
            (
                "RO-26",
                "Rol solo lectura",
                t_lector,
                "DELETE",
                detalle,
                "/datasets/<id>/",
                None,
                403,
            ),
            ("RO-27", "Rol solo lectura", t_lector, "GET", "/users/", "/users/", None, 403),
        ]

        cliente = APIClient(raise_request_exception=False)
        resultados = []
        for caso_id, rol, token, metodo, ruta, mostrada, datos, esperado in casos:
            cliente.credentials()
            if token:
                cliente.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
            url = f"{API}{ruta}"
            if datos is None:
                respuesta = getattr(cliente, metodo.lower())(url)
            else:
                respuesta = getattr(cliente, metodo.lower())(url, datos, format="json")
            obtenido = respuesta.status_code
            resultados.append(
                {
                    "ID": caso_id,
                    "Rol": rol,
                    "Petición": f"{metodo} {mostrada}",
                    "Esperado": esperado,
                    "Obtenido": obtenido,
                    "Resultado": "PASÓ" if obtenido == esperado else "FALLÓ",
                }
            )
        return resultados

    # ------------------------------------------------------------------
    # Salida
    # ------------------------------------------------------------------
    def mostrar(self, resultados):
        anchos = {c: max(len(c), *(len(str(r[c])) for r in resultados)) for c in COLUMNAS}
        encabezado = "  ".join(c.ljust(anchos[c]) for c in COLUMNAS)
        self.stdout.write(encabezado)
        self.stdout.write("-" * len(encabezado))
        for r in resultados:
            fila = "  ".join(
                str(r[c]).rjust(anchos[c])
                if c in ("Esperado", "Obtenido")
                else str(r[c]).ljust(anchos[c])
                for c in COLUMNAS
            )
            estilo = self.style.SUCCESS if r["Resultado"] == "PASÓ" else self.style.ERROR
            self.stdout.write(estilo(fila))

    def guardar(self, resultados, carpeta):
        carpeta.mkdir(parents=True, exist_ok=True)
        ruta = carpeta / ARCHIVO
        pasaron = sum(r["Resultado"] == "PASÓ" for r in resultados)
        fecha = timezone.localtime().strftime("%d/%m/%Y %H:%M")
        lineas = [
            "# Matriz de pruebas de permisos",
            "",
            f"Generada el {fecha} con `python manage.py matriz_permisos`.",
            "",
            "Cada fila es una petición real a la API. `—` significa sin token.",
            "",
            "| " + " | ".join(COLUMNAS) + " |",
            "|" + "---|" * len(COLUMNAS),
            *("| " + " | ".join(str(r[c]) for c in COLUMNAS) + " |" for r in resultados),
            "",
            f"**{pasaron} de {len(resultados)} casos pasaron.**",
            "",
        ]
        ruta.write_text("\n".join(lineas), encoding="utf-8")
        return ruta
