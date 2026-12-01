from django.core.management.base import BaseCommand

from apps.users.models import AccessPermission, Role
from apps.users.permission_matrix import apply_initial_matrix


class Command(BaseCommand):
    help = "Carga (o completa) la matriz inicial de roles y permisos. Idempotente."

    def handle(self, *args, **options):
        apply_initial_matrix(Role, AccessPermission)
        self.stdout.write(
            self.style.SUCCESS(
                f"Matriz cargada: {Role.objects.count()} roles, "
                f"{AccessPermission.objects.count()} permisos."
            )
        )
