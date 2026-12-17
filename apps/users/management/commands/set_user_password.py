"""Creates or updates the login credentials of a platform user.

Usage:
    python manage.py set_user_password ana@example.com --username analima

The password is requested interactively so it does not appear in shell history,
and validated using AUTH_PASSWORD_VALIDATORS.
"""

import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from apps.users.models import User


class Command(BaseCommand):
    help = "Crea o actualiza las credenciales de acceso de un usuario."

    def add_arguments(self, parser):
        parser.add_argument(
            "email",
            help="Correo del perfil de BioGestor.",
        )
        parser.add_argument(
            "--username",
            help="Nombre de usuario para iniciar sesión (obligatorio si aún no hay cuenta).",
        )

    def handle(self, *args, email, username=None, **options):
        profile = User.objects.select_related("account").filter(email__iexact=email).first()

        if profile is None:
            raise CommandError(f"No existe un usuario con el correo {email}.")

        if profile.account is None and username is None:
            raise CommandError("Debes proporcionar --username para crear una cuenta.")

        account_model = get_user_model()
        account = profile.account or account_model()

        if username is not None:
            username = username.strip()
            if "@" in username:
                raise CommandError("El nombre de usuario no puede contener '@'.")
            if (
                account_model.objects.filter(username__iexact=username)
                .exclude(pk=account.pk)
                .exists()
            ):
                raise CommandError(
                    "Ya existe ese nombre de usuario, sin distinguir mayúsculas y minúsculas."
                )
            account.username = username

        account.email = profile.email or ""

        try:
            account.full_clean(exclude=["password"])
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from error

        password = getpass.getpass("Contraseña: ")

        if password != getpass.getpass("Repite la contraseña: "):
            raise CommandError("Las contraseñas no coinciden.")

        try:
            validate_password(password, user=account)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from error

        try:
            with transaction.atomic():
                account.set_password(password)
                account.save()

                if profile.account_id != account.pk:
                    profile.account = account
                    profile.save(update_fields=["account"])

        except IntegrityError as error:
            raise CommandError(
                "No se pudieron guardar las credenciales. "
                "Verifica que el nombre de usuario esté disponible."
            ) from error

        self.stdout.write(
            self.style.SUCCESS(
                f"Credenciales guardadas para {profile.email}. "
                f"Nombre de usuario: {account.username}"
            )
        )
