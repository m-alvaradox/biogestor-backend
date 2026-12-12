"""OpenAPI components shared by BioGestor endpoints."""

from django.urls import reverse
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.utils import OpenApiParameter, inline_serializer
from rest_framework import serializers


class PlatformJWTScheme(OpenApiAuthenticationExtension):
    target_class = "apps.users.authentication.PlatformJWTAuthentication"
    name = "bearerAuth"
    priority = 1

    def get_security_definition(self, auto_schema):
        return {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "JWT de acceso devuelto por login o refresh. Requiere un perfil activo.",
        }


class DetailErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()


class ProblemFieldSerializer(serializers.Serializer):
    field = serializers.CharField()
    message = serializers.CharField()


class ProblemSerializer(DetailErrorSerializer):
    type = serializers.URLField()
    title = serializers.CharField()
    status = serializers.IntegerField()
    code = serializers.CharField()
    request_id = serializers.UUIDField()
    errors = ProblemFieldSerializer(many=True, required=False)


def problem_responses(*statuses):
    return {(code, "application/problem+json"): ProblemSerializer for code in statuses}


CURSOR_PARAMS = [
    OpenApiParameter(
        "limit", int, description="Tamaño de página entre 1 y 100. Predeterminado 20."
    ),
    OpenApiParameter("cursor", str, description="Valor de next_cursor de la página anterior."),
]


def cursor_page(name, item_serializer):
    return inline_serializer(
        name,
        fields={
            "items": item_serializer(many=True),
            "next_cursor": serializers.CharField(allow_null=True),
        },
        many=False,
    )


def document_health_endpoints(result, generator, request, public):
    """Describe the two plain Django JSON views, which DRF does not discover."""
    for route, summary, responses in (
        (
            "health",
            "Comprobar el servicio HTTP",
            {200: {"status": "ok", "service": "biogestor-backend"}},
        ),
        (
            "health-database",
            "Comprobar la conexión a PostgreSQL",
            {
                200: {"status": "ok", "database": "ok"},
                503: {"status": "error", "database": "unavailable"},
            },
        ),
    ):
        result["paths"][reverse(route)] = {
            "get": {
                "operationId": route.replace("-", "_"),
                "tags": ["Estado"],
                "summary": summary,
                "responses": {
                    str(status): {
                        "description": "Servicio disponible"
                        if status == 200
                        else "Base no disponible",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        key: {"type": "string", "enum": [value]}
                                        for key, value in fields.items()
                                    },
                                    "required": list(fields),
                                }
                            }
                        },
                    }
                    for status, fields in responses.items()
                },
            }
        }
    return result
