# S4-22 · Auditoría interna

[Issue #62](https://github.com/m-alvaradox/biogestor-backend/issues/62) · PB-17

`AuditLog` guarda la identidad del perfil que actúa, la acción, el tipo e identificador del recurso, el resultado y la fecha de registro. El UUID interno de solicitud es opcional. Un rechazo puede registrarse sin actor o recurso identificado.

## Integración

Las operaciones de cuentas y de creación o edición de roles ya registran eventos. La autorización sigue en las vistas y servicios existentes. Para ampliar la cobertura a catálogos, modelos, experimentos o credenciales de integración, invoca el servicio desde la operación autorizada y pasa el objeto persistido, nunca el cuerpo HTTP.

```python
from django.db import transaction

from apps.audit.models import AuditAction
from apps.audit.service import record_event

with transaction.atomic():
    entry.is_active = False
    entry.save(update_fields=["is_active"])
    record_event(actor=profile, action=AuditAction.DEACTIVATED, resource=entry)
```

Para eliminación, registra el evento antes de llamar a `delete()` en la misma transacción. Si la operación falla o se revierte, el evento de éxito también se revierte. Para conservar un fallo después de la reversión, llama al servicio después de salir del bloque fallido, con `AuditResult.FAILURE` o `AuditResult.DENIED` y el tipo de recurso enumerado cuando no se conozca su ID.

El servicio guarda solo campos estructurados. Carece de parámetros para contraseñas, secretos, tokens, cabeceras, cuerpos HTTP o instantáneas de valores anteriores y nuevos. Para tokens de integración se debe vincular exclusivamente la fila persistida mediante su clave primaria interna UUID o numérica. Los logs operativos de cuentas siguen emitiendo solo los identificadores que ya usaban.

## Acceso y retención

Los eventos se consultan exclusivamente desde operaciones internas autorizadas. La tabla carece de rutas HTTP y de registro en Django Admin. PostgreSQL bloquea `UPDATE` y `DELETE` ordinarios, incluidas las escrituras masivas del ORM. La referencia al actor está protegida mientras existan eventos.

La política de retención y el procedimiento para una eventual depuración de registros quedan pendientes de decisión. La migración carece de una purga automática y la reversión de la protección se realiza por separado del esquema.

## Verificación

```bash
python manage.py makemigrations --check --dry-run
python manage.py test apps.audit apps.users --noinput
```
