from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.urls import reverse
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiTypes,
    extend_schema,
    inline_serializer,
)
from rest_framework import status
from rest_framework.exceptions import APIException, ParseError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from apps.core.schema import problem_responses
from apps.users.permissions import Resource

from .metric_serializers import MetricDefinitionSerializer, MetricDefinitionWriteSerializer
from .views import MODEL_ID, ModelAPIView, _parse_uuid

METRIC_ID = OpenApiParameter("metric_id", OpenApiTypes.UUID, OpenApiParameter.PATH)
METRIC_EXAMPLE = OpenApiExample(
    "Definición decimal sin unidad",
    value={"key": "accuracy", "name": "Exactitud", "data_type": "decimal", "is_required": True},
    request_only=True,
)
INVALID_UNIT_EXAMPLE = OpenApiExample(
    "Unidad fuera del catálogo permitido",
    response_only=True,
    status_codes=["422"],
    media_type="application/problem+json",
    value={
        "type": "https://example.com/problems/validation-error",
        "title": "Error de validación",
        "status": 422,
        "detail": "Uno o más campos incumplen las reglas de registro.",
        "code": "VALIDATION_ERROR",
        "request_id": "3f3661e8-9a0d-4626-a946-5f4d47b19a0b",
        "errors": [
            {
                "field": "/unit_id",
                "message": "Selecciona una unidad activa del catálogo de métricas.",
            }
        ],
    },
)
HISTORICAL_FIELDS = ("key", "data_type", "unit_id")
HISTORICAL_CONFLICT = "La clave, el tipo y la unidad de una métrica en uso no pueden cambiarse."


class MetricConflict(APIException):
    status_code = status.HTTP_409_CONFLICT


def _write_conflict(error):
    diagnostics = getattr(error.__cause__, "diag", None)
    constraint = getattr(diagnostics, "constraint_name", None)
    if constraint == "metric_definition_model_key":
        raise MetricConflict("Ya existe una definición con esa clave en el modelo.") from error
    if constraint == "experiment_protect_metric_definition":
        raise MetricConflict(HISTORICAL_CONFLICT) from error


class MetricAPIView(ModelAPIView):
    permission_resource = Resource.METRIC_DEFINITIONS
    problem_resource = "MetricDefinition"

    def get_serializer_class(self):
        return MetricDefinitionSerializer

    def get_model(self, model_id, *, lock=False):
        queryset = self.get_queryset()
        if lock:
            queryset = queryset.select_for_update(no_key=True)
        return get_object_or_404(queryset, pk=_parse_uuid(model_id))

    def read_payload(self, request, instance=None):
        if request.stream is None:
            raise ParseError("El cuerpo JSON es obligatorio.")
        serializer = MetricDefinitionWriteSerializer(
            instance, data=request.data, partial=instance is not None
        )
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data


@extend_schema(tags=["Métricas"], parameters=[MODEL_ID])
class MetricListView(MetricAPIView):
    @extend_schema(
        operation_id="model_metrics_list",
        parameters=[
            OpenApiParameter(
                "include_inactive", bool, description="Incluye definiciones inactivas."
            )
        ],
        responses={
            200: inline_serializer(
                "MetricDefinitionList", {"items": MetricDefinitionSerializer(many=True)}
            ),
            **problem_responses(400, 401, 403, 404),
        },
    )
    def get(self, request, model_id):
        model = self.get_model(model_id)
        include_inactive = request.query_params.get("include_inactive", "false")
        if include_inactive not in {"true", "false"}:
            raise ParseError("include_inactive debe ser true o false.")
        entries = model.metric_definitions.select_related("unit").order_by("key")
        if include_inactive == "false":
            entries = entries.filter(is_active=True)
        return Response({"items": self.get_serializer(entries, many=True).data})

    @extend_schema(
        operation_id="model_metrics_create",
        request=MetricDefinitionWriteSerializer,
        examples=[METRIC_EXAMPLE, INVALID_UNIT_EXAMPLE],
        responses={
            201: MetricDefinitionSerializer,
            **problem_responses(400, 401, 403, 404, 409, 422),
        },
    )
    def post(self, request, model_id):
        try:
            with transaction.atomic():
                model = self.get_model(model_id, lock=True)
                metric = model.metric_definitions.create(**self.read_payload(request))
        except IntegrityError as error:
            _write_conflict(error)
            raise
        return Response(
            self.get_serializer(metric).data,
            status=status.HTTP_201_CREATED,
            headers={"Location": reverse("model-metric-detail", args=[model.pk, metric.pk])},
        )


@extend_schema(tags=["Métricas"], parameters=[MODEL_ID, METRIC_ID])
class MetricDetailView(MetricAPIView):
    def get_metric(self, model_id, metric_id, *, lock=False):
        model = self.get_model(model_id)
        queryset = model.metric_definitions.all()
        queryset = queryset.select_for_update() if lock else queryset.select_related("unit")
        return get_object_or_404(queryset, pk=_parse_uuid(metric_id, "metric_id"))

    @extend_schema(
        operation_id="model_metrics_retrieve",
        responses={200: MetricDefinitionSerializer, **problem_responses(400, 401, 403, 404)},
    )
    def get(self, request, model_id, metric_id):
        return Response(self.get_serializer(self.get_metric(model_id, metric_id)).data)

    @extend_schema(
        operation_id="model_metrics_update",
        request=MetricDefinitionWriteSerializer,
        description="Las métricas en uso conservan su clave, su tipo y su unidad.",
        responses={
            200: MetricDefinitionSerializer,
            **problem_responses(400, 401, 403, 404, 409, 422),
        },
    )
    def patch(self, request, model_id, metric_id):
        try:
            with transaction.atomic():
                metric = self.get_metric(model_id, metric_id, lock=True)
                changes = self.read_payload(request, metric)
                if any(
                    field in changes and changes[field] != getattr(metric, field)
                    for field in HISTORICAL_FIELDS
                ) and (metric.has_legacy_values() or metric.metric_values.exists()):
                    raise MetricConflict(HISTORICAL_CONFLICT)
                for field, value in changes.items():
                    setattr(metric, field, value)
                metric.save(update_fields=[*changes, "updated_at"])
        except IntegrityError as error:
            _write_conflict(error)
            raise
        return Response(self.get_serializer(metric).data)

    @extend_schema(
        operation_id="model_metrics_delete",
        description="Para conservar resultados históricos, desactiva las definiciones en uso.",
        responses={204: None, **problem_responses(400, 401, 403, 404, 409)},
    )
    def delete(self, request, model_id, metric_id):
        try:
            with transaction.atomic():
                self.get_metric(model_id, metric_id, lock=True).delete()
        except ProtectedError as error:
            raise MetricConflict(
                "La métrica está en uso. Desactívala para conservar sus valores."
            ) from error
        return Response(status=status.HTTP_204_NO_CONTENT)
