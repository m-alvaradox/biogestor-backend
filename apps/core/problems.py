"""Problem Details responses for the version and model catalogs."""

import logging
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import set_rollback


class ChecksumValidationError(APIException):
    status_code = 400
    default_detail = {"checksum": ["El checksum no es válido."]}


_PROBLEMS = {
    400: ("INVALID_REQUEST", "invalid-request", "Solicitud inválida"),
    401: ("UNAUTHENTICATED", "unauthenticated", "Autenticación requerida"),
    403: ("FORBIDDEN", "forbidden", "Acceso denegado"),
    404: ("NOT_FOUND", "not-found", "Recurso no encontrado"),
    409: ("CONFLICT", "conflict", "Conflicto"),
    415: ("UNSUPPORTED_MEDIA_TYPE", "unsupported-media-type", "Tipo de contenido no admitido"),
    422: ("VALIDATION_ERROR", "validation-error", "Error de validación"),
    500: ("INTERNAL_ERROR", "internal-error", "Error interno"),
}


def _flatten_errors(value, pointer=""):
    if isinstance(value, dict):
        for field, messages in value.items():
            if field == "non_field_errors":
                child_pointer = pointer
            else:
                escaped_field = str(field).replace("~", "~0").replace("/", "~1")
                child_pointer = f"{pointer}/{escaped_field}"
            yield from _flatten_errors(messages, child_pointer)
        return

    if isinstance(value, list):
        if all(not isinstance(messages, (dict, list)) for messages in value):
            for messages in value:
                yield {"field": pointer, "message": str(messages)}
            return
        for index, messages in enumerate(value):
            yield from _flatten_errors(messages, f"{pointer}/{index}")
        return

    yield {"field": pointer, "message": str(value)}


def _problem(status_code, detail, request_id, *, headers=None, errors=None, title=None):
    code, suffix, default_title = _PROBLEMS[status_code]
    data = {
        "type": f"{settings.BIOGESTOR_PROBLEM_TYPE_BASE_URL}/{suffix}",
        "title": title or default_title,
        "status": status_code,
        "detail": detail,
        "code": code,
        "request_id": request_id,
    }
    if errors:
        data["errors"] = errors
    return Response(
        data, status=status_code, headers=headers, content_type="application/problem+json"
    )


class ProblemDetailsMixin:
    problem_logger = logging.getLogger(__name__)
    problem_resource = "catálogo"
    problem_conflict_title = None

    def handle_exception(self, error):
        request_id = str(uuid4())
        if not isinstance(error, (APIException, Http404, DjangoPermissionDenied)):
            set_rollback()
            self.problem_logger.error(
                "Error de %s. request_id=%s", self.problem_resource, request_id, exc_info=error
            )
            return _problem(500, "Ocurrió un error inesperado.", request_id)

        response = super().handle_exception(error)
        status_code = 422 if isinstance(error, ValidationError) else response.status_code
        if status_code not in _PROBLEMS:
            return response

        errors = None
        if status_code == 422 or (
            status_code == 400 and isinstance(error, ChecksumValidationError)
        ):
            detail = "Uno o más campos incumplen las reglas de registro."
            errors = list(_flatten_errors(response.data))
        elif status_code == 401:
            detail = "La solicitud requiere un JWT de plataforma válido y un perfil activo."
        elif status_code == 404:
            detail = "El recurso solicitado no existe en la ruta indicada."
        else:
            detail = str(response.data.get("detail", _PROBLEMS[status_code][2]))
        headers = dict(response.items())
        headers.pop("Content-Type", None)
        title = self.problem_conflict_title if status_code == 409 else None
        return _problem(
            status_code, detail, request_id, headers=headers, errors=errors, title=title
        )
