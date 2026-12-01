from getpass import getpass

from django.core.management.base import BaseCommand, CommandError

from apps.users.models import User


class Command(BaseCommand):
    help = "Asigna una contraseña a un usuario existente de BioGestor."

    def add_arguments(self, parser):
        parser.add_argument("email")

    def handle(self, *args, **options):
        user = User.objects.filter(email__iexact=options["email"]).first()
        if user is None:
            raise CommandError("No existe un usuario con ese correo.")

        password = getpass("Nueva contraseña: ")
        if not password or password != getpass("Repite la contraseña: "):
            raise CommandError("Las contraseñas están vacías o no coinciden.")

        user.set_password(password)
        user.save(update_fields=["password"])
        self.stdout.write(self.style.SUCCESS(f"Contraseña actualizada para {user.email}."))
