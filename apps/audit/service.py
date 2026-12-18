"""Write structured events without copying request payloads or resource fields."""

import re
from uuid import UUID

from django.db.models import Model

from apps.users.models import User

from .models import AuditAction, AuditLog, AuditResource, AuditResult


def record_event(
    *,
    actor: User | None,
    action: AuditAction,
    resource: Model | None = None,
    resource_type: AuditResource | None = None,
    result: AuditResult = AuditResult.SUCCESS,
    request_id: UUID | None = None,
) -> AuditLog:
    """Insert an event in the current transaction on the resource's database."""
    action = AuditAction(action)
    result = AuditResult(result)
    if request_id is not None and not isinstance(request_id, UUID):
        raise ValueError("El identificador de solicitud debe ser un UUID interno.")

    if resource is None:
        if result == AuditResult.SUCCESS:
            raise ValueError("Un evento exitoso requiere un recurso persistido.")
        kind = AuditResource(resource_type)
        resource_id = None
        using = actor._state.db if actor is not None else None
    else:
        if resource_type is not None or resource._state.adding or resource.pk is None:
            raise ValueError("Usa un recurso persistido y deja que el servicio determine su tipo.")
        kind = AuditResource(resource._meta.label_lower)
        identifier = resource.pk
        if kind == AuditResource.ROLE:
            if not isinstance(identifier, str) or not re.fullmatch(
                r"[a-z][a-z0-9_]{1,29}", identifier
            ):
                raise ValueError("El identificador del rol no es válido.")
        elif not isinstance(identifier, (int, UUID)):
            raise ValueError("El recurso debe identificarse por su clave primaria interna.")
        resource_id = str(identifier)
        using = resource._state.db

    return AuditLog.objects.using(using).create(
        actor=actor,
        action=action,
        resource_type=kind,
        resource_id=resource_id,
        result=result,
        request_id=request_id,
    )
