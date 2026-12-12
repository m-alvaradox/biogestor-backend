import re
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import Exists, Max, OuterRef, ProtectedError
from django.shortcuts import get_object_or_404
from django.urls import reverse
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema, extend_schema_view
from rest_framework import status
from rest_framework.exceptions import NotFound, ParseError, ValidationError
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.problems import ChecksumValidationError
from apps.core.schema import CURSOR_PARAMS, DetailErrorSerializer, cursor_page, problem_responses
from apps.ml_models.models import ModelVersionDatasetVersion
from apps.users.authentication import PlatformJWTAuthentication, get_profile
from apps.users.permissions import HasRolePermission, Operation, Resource

from .models import Dataset, DatasetVersion
from .pagination import DatasetPagination, paginate_dataset_versions
from .problems import DatasetVersionConflict, DatasetVersionProblemMixin
from .serializers import (
    DatasetCreateSerializer,
    DatasetDetailSerializer,
    DatasetListSerializer,
    DatasetUpdateSerializer,
    DatasetVersionCreateSerializer,
    DatasetVersionSerializer,
)
from .validators import available_version_label, validate_storage_uri

DATASET_ID = OpenApiParameter("dataset_id", OpenApiTypes.INT64, OpenApiParameter.PATH)
DATASET_VERSION_ID = OpenApiParameter(
    "dataset_version_id", OpenApiTypes.UUID, OpenApiParameter.PATH
)
DATASET_WRITE_DEBUG = "Disponible únicamente con DEBUG activado y permiso de administración."


class DatasetViewMixin:
    queryset = Dataset.objects.select_related("owner", "type_entry", "status_entry")
    permission_classes = [IsAuthenticated, HasRolePermission]
    permission_resource = Resource.DATASETS


@extend_schema_view(
    get=extend_schema(
        tags=["Datasets"],
        parameters=[
            OpenApiParameter("type_id", OpenApiTypes.UUID),
            OpenApiParameter("status_id", OpenApiTypes.UUID),
            OpenApiParameter("type", str, enum=Dataset.DatasetType.values),
            OpenApiParameter("status", str, enum=Dataset.Status.values),
            OpenApiParameter("owner", OpenApiTypes.INT64),
            OpenApiParameter("page_size", int, description="Tamaño de página entre 1 y 100."),
        ],
    ),
    post=extend_schema(
        tags=["Datasets"],
        description=DATASET_WRITE_DEBUG,
        responses={201: DatasetCreateSerializer, 404: DetailErrorSerializer},
    ),
)
class DatasetListView(DatasetViewMixin, ListCreateAPIView):
    serializer_class = DatasetListSerializer
    pagination_class = DatasetPagination
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ["name", "description", "species"]
    ordering_fields = ["name", "created_at", "capture_date", "type"]
    ordering = ["-created_at"]

    def get_queryset(self):
        queryset = super().get_queryset()
        params = self.request.query_params

        for field in ("type", "status"):
            raw_identifier = params.get(f"{field}_id")
            if raw_identifier is not None:
                try:
                    identifier = UUID(raw_identifier)
                except ValueError as error:
                    raise ValidationError({f"{field}_id": "Indica un UUID válido."}) from error
                queryset = queryset.filter(**{f"{field}_entry_id": identifier})

        dataset_type = params.get("type")
        if dataset_type:
            if dataset_type not in Dataset.DatasetType.values:
                raise ValidationError({"type": f"Valor no válido: {dataset_type}."})
            queryset = queryset.filter(type=dataset_type)

        status = params.get("status")
        if status:
            if status not in Dataset.Status.values:
                raise ValidationError({"status": f"Valor no válido: {status}."})
            queryset = queryset.filter(status=status)

        owner = params.get("owner")
        if owner:
            if not owner.isdigit():
                raise ValidationError({"owner": "Debe ser un id numérico."})
            queryset = queryset.filter(owner_id=int(owner))

        return queryset

    def get_serializer_class(self):
        if self.request.method == "POST":
            return DatasetCreateSerializer
        return DatasetListSerializer

    def create(self, request, *args, **kwargs):
        if not settings.DEBUG:
            raise NotFound("No encontrado.")

        return super().create(request, *args, **kwargs)


@extend_schema(tags=["Datasets"])
@extend_schema_view(
    put=extend_schema(
        description=DATASET_WRITE_DEBUG,
        responses={200: DatasetUpdateSerializer, 404: DetailErrorSerializer},
    ),
    patch=extend_schema(
        description=DATASET_WRITE_DEBUG,
        responses={200: DatasetUpdateSerializer, 404: DetailErrorSerializer},
    ),
    delete=extend_schema(
        description=DATASET_WRITE_DEBUG,
        responses={204: None, 404: DetailErrorSerializer, 409: DetailErrorSerializer},
    ),
)
class DatasetDetailView(DatasetViewMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = DatasetDetailSerializer

    def get_serializer_class(self):
        if self.request.method in ["PUT", "PATCH"]:
            return DatasetUpdateSerializer

        return DatasetDetailSerializer

    def update(self, request, *args, **kwargs):
        if not settings.DEBUG:
            raise NotFound("No encontrado.")

        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        if not settings.DEBUG:
            raise NotFound("No encontrado.")

        try:
            with transaction.atomic():
                dataset = get_object_or_404(Dataset.objects.select_for_update(), pk=kwargs["pk"])
                self.check_object_permissions(request, dataset)
                self.perform_destroy(dataset)
        except ProtectedError as error:
            if not any(isinstance(item, DatasetVersion) for item in error.protected_objects):
                raise
            return Response(
                {"detail": "El dataset tiene versiones registradas."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


_INT64_TEXT = re.compile(r"[0-9]{1,19}")


def _parse_dataset_id(value):
    if not _INT64_TEXT.fullmatch(value) or not 1 <= (identifier := int(value)) <= 2**63 - 1:
        raise ParseError("dataset_id debe ser un entero positivo de 64 bits.")
    return identifier


def _parse_version_id(value):
    try:
        identifier = UUID(value)
    except ValueError as error:
        raise ParseError("dataset_version_id debe ser un UUID canónico.") from error
    if str(identifier) != value:
        raise ParseError("dataset_version_id debe ser un UUID canónico.")
    return identifier


def _is_version_number_conflict(error):
    cause = error.__cause__
    if connection.vendor == "sqlite":
        table = DatasetVersion._meta.db_table
        return str(cause) == f"UNIQUE constraint failed: {table}.dataset_id, {table}.version_number"
    diagnostics = getattr(cause, "diag", None)
    return getattr(diagnostics, "constraint_name", None) == "dataset_version_number_unique"


def _is_version_label_conflict(error):
    cause = error.__cause__
    if connection.vendor == "sqlite":
        table = DatasetVersion._meta.db_table
        return str(cause) == f"UNIQUE constraint failed: {table}.dataset_id, {table}.version_label"
    diagnostics = getattr(cause, "diag", None)
    return getattr(diagnostics, "constraint_name", None) == "dataset_version_label_unique"


@extend_schema(tags=["Versiones de datasets"], parameters=[DATASET_ID])
class DatasetVersionAPIView(DatasetVersionProblemMixin, APIView):
    authentication_classes = [PlatformJWTAuthentication]
    permission_classes = [IsAuthenticated, HasRolePermission]
    permission_resource = Resource.DATASET_VERSIONS
    permission_denied_messages = {
        Operation.CREATE: "El registro requiere un perfil de administrador activo.",
    }
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    def version_queryset(self):
        return DatasetVersion.objects.annotate(
            has_links=Exists(
                ModelVersionDatasetVersion.objects.filter(dataset_version_id=OuterRef("pk"))
            )
        )


class DatasetVersionListView(DatasetVersionAPIView):
    @extend_schema(
        operation_id="datasets_versions_list",
        parameters=CURSOR_PARAMS,
        responses={
            200: cursor_page("DatasetVersionPage", DatasetVersionSerializer),
            **problem_responses(400, 401, 403, 404),
        },
    )
    def get(self, request, dataset_id):
        dataset = get_object_or_404(Dataset, pk=_parse_dataset_id(dataset_id))
        page, next_cursor = paginate_dataset_versions(
            self.version_queryset().filter(dataset=dataset), request.query_params, dataset.pk
        )
        items = DatasetVersionSerializer(page, many=True).data
        return Response({"items": items, "next_cursor": next_cursor})

    @extend_schema(
        request=DatasetVersionCreateSerializer,
        responses={
            201: DatasetVersionSerializer,
            **problem_responses(400, 401, 403, 404, 409, 422),
        },
    )
    def post(self, request, dataset_id):
        # Active profile and role were already checked by HasRolePermission.
        profile = get_profile(request.user)

        parent_id = _parse_dataset_id(dataset_id)
        if request.stream is None:
            raise ParseError("El cuerpo JSON es obligatorio.")
        serializer = DatasetVersionCreateSerializer(data=request.data)
        try:
            with transaction.atomic():
                dataset = get_object_or_404(Dataset.objects.select_for_update(), pk=parent_id)
                serializer.is_valid()
                if "checksum" in serializer.errors:
                    raise ChecksumValidationError(serializer.errors)
                serializer.is_valid(raise_exception=True)
                values = dict(serializer.validated_data)
                if "version_number" not in values:
                    maximum = (
                        DatasetVersion.objects.filter(dataset=dataset).aggregate(
                            maximum=Max("version_number")
                        )["maximum"]
                        or 0
                    )
                    if maximum >= 2_147_483_647:
                        raise ValidationError(
                            {"version_number": ["No hay números de versión disponibles."]}
                        )
                    values["version_number"] = maximum + 1
                if "version_label" not in values:
                    reserved_labels = set(
                        DatasetVersion.objects.filter(dataset=dataset).values_list(
                            "version_label", flat=True
                        )
                    )
                    values["version_label"] = available_version_label(
                        reserved_labels,
                        f"v{values['version_number']}",
                    )
                try:
                    validate_storage_uri(values["storage_uri"], values["version_number"])
                except DjangoValidationError as error:
                    raise ValidationError({"storage_uri": error.messages}) from error
                version = DatasetVersion.objects.create(
                    dataset=dataset,
                    created_by=profile,
                    **values,
                )
        except IntegrityError as error:
            if _is_version_label_conflict(error):
                raise DatasetVersionConflict(
                    "La etiqueta de versión ya está registrada en este dataset."
                ) from error
            if not _is_version_number_conflict(error):
                raise
            raise DatasetVersionConflict() from error

        location = reverse("dataset-version-detail", args=[dataset.pk, version.pk])
        return Response(
            DatasetVersionSerializer(version).data,
            status=status.HTTP_201_CREATED,
            headers={"Location": location},
        )


class DatasetVersionDetailView(DatasetVersionAPIView):
    problem_conflict_title = None

    @extend_schema(
        parameters=[DATASET_VERSION_ID],
        responses={200: DatasetVersionSerializer, **problem_responses(400, 401, 403, 404)},
    )
    def get(self, request, dataset_id, dataset_version_id):
        version = get_object_or_404(
            self.version_queryset(),
            dataset_id=_parse_dataset_id(dataset_id),
            pk=_parse_version_id(dataset_version_id),
        )
        return Response(DatasetVersionSerializer(version).data)

    @extend_schema(
        parameters=[DATASET_VERSION_ID],
        description="Elimina una versión sin vínculos. Si tiene vínculos, devuelve 409.",
        responses={204: None, **problem_responses(400, 401, 403, 404, 409)},
    )
    def delete(self, request, dataset_id, dataset_version_id):
        try:
            with transaction.atomic():
                version = get_object_or_404(
                    DatasetVersion.objects.select_for_update(),
                    dataset_id=_parse_dataset_id(dataset_id),
                    pk=_parse_version_id(dataset_version_id),
                )
                version.delete()
        except ProtectedError as error:
            raise DatasetVersionConflict(
                "La versión del dataset tiene vínculos registrados."
            ) from error
        return Response(status=status.HTTP_204_NO_CONTENT)
