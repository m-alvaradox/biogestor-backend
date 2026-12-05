"""Problem Details responses scoped to the dataset version API."""

import logging
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import set_rollback

logger = logging.getLogger(__name__)

_PROBLEMS = {
    400: ("INVALID_REQUEST", "invalid-request", "Solicitud inválida"),
    401: ("UNAUTHENTICATED", "unauthenticated", "Autenticación requerida"),
    403: ("FORBIDDEN", "forbidden", "Acceso denegado"),
    404: ("NOT_FOUND", "not-found", "Recurso no encontrado"),
    409: ("CONFLICT", "conflict", "Clave duplicada"),
    415: ("UNSUPPORTED_MEDIA_TYPE", "unsupported-media-type", "Tipo de contenido no admitido"),
    422: ("VALIDATION_ERROR", "validation-error", "Error de validación"),
    500: ("INTERNAL_ERROR", "internal-error", "Error interno"),
}


class DatasetVersionConflict(APIException):
    status_code = 409
    default_detail = "El número de versión ya está registrado en este dataset."


def _problem(status_code, detail, request_id, *, headers=None, errors=None):
    code, suffix, title = _PROBLEMS[status_code]
    data = {
        "type": f"{settings.BIOGESTOR_PROBLEM_TYPE_BASE_URL}/{suffix}",
        "title": title,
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


class DatasetVersionProblemMixin:
    def handle_exception(self, error):
        request_id = str(uuid4())
        if not isinstance(error, (APIException, Http404, DjangoPermissionDenied)):
            set_rollback()
            logger.error("Error de DatasetVersion. request_id=%s", request_id, exc_info=error)
            return _problem(500, "Ocurrió un error inesperado.", request_id)

        response = super().handle_exception(error)
        status_code = 422 if isinstance(error, ValidationError) else response.status_code
        if status_code not in _PROBLEMS:
            return response

        errors = None
        if status_code == 422:
            detail = "Uno o más campos incumplen las reglas de registro."
            errors = []
            for field, messages in response.data.items():
                pointer = "/" + field.replace("~", "~0").replace("/", "~1")
                if field == "non_field_errors":
                    pointer = ""
                errors.extend({"field": pointer, "message": str(message)} for message in messages)
        elif status_code == 401:
            detail = "La solicitud requiere un JWT de plataforma válido y un perfil activo."
        elif status_code == 404:
            detail = "El recurso solicitado no existe en la ruta indicada."
        else:
            detail = str(response.data.get("detail", _PROBLEMS[status_code][2]))
        headers = dict(response.items())
        headers.pop("Content-Type", None)
        return _problem(status_code, detail, request_id, headers=headers, errors=errors)
