import logging
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import Max, Prefetch, ProtectedError, prefetch_related_objects
from django.urls import reverse
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema
from rest_framework import status
from rest_framework.exceptions import APIException, NotAuthenticated, ParseError, ValidationError
from rest_framework.generics import GenericAPIView, get_object_or_404
from rest_framework.parsers import JSONParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from apps.core.pagination import keyset_page
from apps.core.problems import ChecksumValidationError, ProblemDetailsMixin
from apps.core.schema import CURSOR_PARAMS, cursor_page, problem_responses
from apps.datasets.models import Dataset, DatasetVersion
from apps.datasets.validators import available_version_label, validate_storage_uri
from apps.datasets.views import _parse_dataset_id
from apps.users.authentication import get_profile
from apps.users.models import User

from .models import MODEL_STATUS_IDS, Model, ModelVersion, ModelVersionDatasetVersion
from .serializers import (
    DatasetLinkedModelVersionSerializer,
    ModelSerializer,
    ModelVersionSerializer,
    ModelVersionWriteSerializer,
    ModelWriteSerializer,
)

MODEL_ID = OpenApiParameter("model_id", OpenApiTypes.UUID, OpenApiParameter.PATH)
MODEL_VERSION_ID = OpenApiParameter("model_version_id", OpenApiTypes.UUID, OpenApiParameter.PATH)


class CanManageModels(BasePermission):
    message = "El catálogo de modelos requiere un perfil de administrador activo."

    def has_permission(self, request, view):
        profile = get_profile(request.user)
        if profile is None or not profile.is_active:
            raise NotAuthenticated()
        return profile.role_id == User.UserRole.ADMINISTRATOR


class ModelConflict(APIException):
    status_code = status.HTTP_409_CONFLICT


def _is_slug_conflict(error):
    cause = error.__cause__
    if connection.vendor == "sqlite":
        return str(cause) == f"UNIQUE constraint failed: {Model._meta.db_table}.slug"
    diagnostics = getattr(cause, "diag", None)
    return getattr(diagnostics, "constraint_name", None) == "ml_model_slug_unique"


def _version_constraint_name(error):
    cause = error.__cause__
    if connection.vendor == "sqlite":
        return str(cause)
    diagnostics = getattr(cause, "diag", None)
    return getattr(diagnostics, "constraint_name", None)


class ModelAPIView(ProblemDetailsMixin, GenericAPIView):
    permission_classes = [IsAuthenticated, CanManageModels]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    queryset = Model.objects.all()
    problem_logger = logging.getLogger(__name__)
    problem_resource = "Model"

    def get_serializer_class(self):
        if self.request.method in {"POST", "PUT", "PATCH"}:
            return ModelWriteSerializer
        return ModelSerializer

    def _save_model(self, request, instance=None, *, partial=False):
        if request.stream is None:
            raise ParseError("El cuerpo JSON es obligatorio.")
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        return serializer.save()


@extend_schema(tags=["Modelos"])
class ModelListView(ModelAPIView):
    @extend_schema(
        operation_id="models_list",
        parameters=CURSOR_PARAMS,
        responses={
            200: cursor_page("ModelPage", ModelSerializer),
            **problem_responses(400, 401, 403),
        },
    )
    def get(self, request):
        page, next_cursor = keyset_page(
            self.get_queryset().select_related("type_entry", "subtype_entry"),
            request.query_params,
            salt="biogestor.models.cursor",
        )
        return Response(
            {"items": ModelSerializer(page, many=True).data, "next_cursor": next_cursor}
        )

    @extend_schema(
        request=ModelWriteSerializer,
        responses={201: ModelSerializer, **problem_responses(400, 401, 403, 409, 422)},
    )
    def post(self, request):
        try:
            with transaction.atomic():
                model = self._save_model(request)
        except IntegrityError as error:
            if not _is_slug_conflict(error):
                raise
            raise ModelConflict("Ya existe un modelo con este slug.") from error

        location = reverse("model-detail", args=[model.pk])
        return Response(
            ModelSerializer(model).data,
            status=status.HTTP_201_CREATED,
            headers={"Location": location},
        )


@extend_schema(tags=["Modelos"], parameters=[MODEL_ID])
class ModelDetailView(ModelAPIView):
    def get_object(self, *, lock=False):
        model_id = _parse_uuid(self.kwargs["model_id"])
        queryset = self.get_queryset()
        if lock:
            queryset = queryset.select_for_update()
        else:
            queryset = queryset.select_related("type_entry", "subtype_entry")
        model = get_object_or_404(queryset, pk=model_id)
        self.check_object_permissions(self.request, model)
        return model

    @extend_schema(responses={200: ModelSerializer, **problem_responses(400, 401, 403, 404)})
    def get(self, request, model_id):
        return Response(ModelSerializer(self.get_object()).data)

    @transaction.atomic
    def _update(self, request, *, partial):
        model = self.get_object(lock=True)
        model = self._save_model(request, model, partial=partial)
        return Response(ModelSerializer(model).data)

    @extend_schema(responses={200: ModelSerializer, **problem_responses(400, 401, 403, 404, 422)})
    def put(self, request, model_id):
        return self._update(request, partial=False)

    @extend_schema(responses={200: ModelSerializer, **problem_responses(400, 401, 403, 404, 422)})
    def patch(self, request, model_id):
        return self._update(request, partial=True)

    @extend_schema(responses={204: None, **problem_responses(400, 401, 403, 404, 409)})
    def delete(self, request, model_id):
        try:
            with transaction.atomic():
                self.get_object(lock=True).delete()
        except ProtectedError as error:
            raise ModelConflict("El modelo tiene versiones registradas.") from error
        return Response(status=status.HTTP_204_NO_CONTENT)


def _parse_uuid(value, field="model_id"):
    try:
        identifier = UUID(value)
        if str(identifier) != value:
            raise ValueError
    except ValueError as error:
        raise ParseError(f"{field} debe ser un UUID canónico.") from error
    return identifier


VERSION_DATASET_USAGES = Prefetch(
    "dataset_usages",
    queryset=ModelVersionDatasetVersion.objects.select_related("dataset_version__dataset").order_by(
        "pk"
    ),
)


@extend_schema(tags=["Versiones de modelos"], parameters=[MODEL_ID])
class ModelVersionListView(ModelAPIView):
    @extend_schema(
        operation_id="models_versions_list",
        parameters=[
            *CURSOR_PARAMS,
            OpenApiParameter("status", str, enum=ModelVersion.Status.values),
            OpenApiParameter("status_id", OpenApiTypes.UUID),
        ],
        responses={
            200: cursor_page("ModelVersionPage", ModelVersionSerializer),
            **problem_responses(400, 401, 403, 404),
        },
    )
    def get(self, request, model_id):
        model = get_object_or_404(self.get_queryset(), pk=_parse_uuid(model_id))
        versions = model.versions.prefetch_related(VERSION_DATASET_USAGES)
        params = request.query_params.copy()
        statuses = params.pop("status", [])
        status_ids = params.pop("status_id", [])
        scope = (str(model.pk),)
        if statuses or status_ids:
            if len(statuses) + len(status_ids) != 1:
                raise ParseError("Indica status o status_id una sola vez.")
            if statuses:
                status_id = MODEL_STATUS_IDS.get(statuses[0])
                if status_id is None:
                    raise ParseError("status no corresponde a un estado válido.")
            else:
                status_id = _parse_uuid(status_ids[0], field="status_id")
            versions = versions.filter(status_entry_id=status_id)
            scope += (str(status_id),)
        page, next_cursor = keyset_page(
            versions,
            params,
            salt="biogestor.model-versions.cursor",
            scope=scope,
        )
        return Response(
            {"items": ModelVersionSerializer(page, many=True).data, "next_cursor": next_cursor}
        )

    @extend_schema(
        description="Registra una versión con al menos un vínculo a un dataset de entrenamiento.",
        request=ModelVersionWriteSerializer,
        responses={201: ModelVersionSerializer, **problem_responses(400, 401, 403, 404, 409, 422)},
    )
    def post(self, request, model_id):
        try:
            with transaction.atomic():
                model = get_object_or_404(
                    self.get_queryset().select_for_update(), pk=_parse_uuid(model_id)
                )
                if request.stream is None:
                    raise ParseError("El cuerpo JSON es obligatorio.")
                serializer = ModelVersionWriteSerializer(data=request.data)
                serializer.is_valid()
                if "checksum" in serializer.errors:
                    raise ChecksumValidationError(serializer.errors)
                serializer.is_valid(raise_exception=True)
                values = dict(serializer.validated_data)
                usages = values.pop("dataset_usages")
                if "version_number" not in values:
                    maximum = (
                        ModelVersion.objects.filter(model=model).aggregate(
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
                        ModelVersion.objects.filter(model=model).values_list(
                            "version_label", flat=True
                        )
                    )
                    values["version_label"] = available_version_label(
                        reserved_labels,
                        f"v{values['version_number']}",
                    )
                try:
                    validate_storage_uri(values["artifact_uri"], values["version_number"])
                except DjangoValidationError as error:
                    raise ValidationError({"artifact_uri": error.messages}) from error
                snapshot_ids = {usage["dataset_version_id"] for usage in usages}
                existing_ids = set(
                    DatasetVersion.objects.select_for_update()
                    .filter(pk__in=snapshot_ids)
                    .order_by("pk")
                    .values_list("pk", flat=True)
                )
                if snapshot_ids - existing_ids:
                    raise ValidationError(
                        {"dataset_usages": ["Una o más versiones de dataset no existen."]}
                    )

                version = model.versions.create(created_by=get_profile(request.user), **values)
                ModelVersionDatasetVersion.objects.bulk_create(
                    [ModelVersionDatasetVersion(model_version=version, **usage) for usage in usages]
                )
        except IntegrityError as error:
            constraint_name = _version_constraint_name(error)
            if constraint_name == "ml_model_version_label_unique":
                raise ModelConflict(
                    "La etiqueta de versión ya está registrada en este modelo."
                ) from error
            if connection.vendor == "sqlite" and constraint_name == (
                f"UNIQUE constraint failed: {ModelVersion._meta.db_table}.model_id, "
                f"{ModelVersion._meta.db_table}.version_label"
            ):
                raise ModelConflict(
                    "La etiqueta de versión ya está registrada en este modelo."
                ) from error
            if constraint_name != "ml_model_version_number_unique":
                raise
            raise ModelConflict("El número de versión ya existe para este modelo.") from error

        prefetch_related_objects([version], VERSION_DATASET_USAGES)
        return Response(
            ModelVersionSerializer(version).data,
            status=status.HTTP_201_CREATED,
            headers={"Location": reverse("model-version-detail", args=[model.pk, version.pk])},
        )


@extend_schema(tags=["Versiones de modelos"], parameters=[MODEL_ID, MODEL_VERSION_ID])
class ModelVersionDetailView(ModelAPIView):
    @extend_schema(responses={200: ModelVersionSerializer, **problem_responses(400, 401, 403, 404)})
    def get(self, request, model_id, model_version_id):
        version = get_object_or_404(
            ModelVersion.objects.prefetch_related(VERSION_DATASET_USAGES),
            model_id=_parse_uuid(model_id),
            pk=_parse_uuid(model_version_id, field="model_version_id"),
        )
        return Response(ModelVersionSerializer(version).data)

    @extend_schema(
        description="Elimina una versión sin vínculos. Si tiene vínculos, devuelve 409.",
        responses={204: None, **problem_responses(400, 401, 403, 404, 409)},
    )
    def delete(self, request, model_id, model_version_id):
        try:
            with transaction.atomic():
                version = get_object_or_404(
                    ModelVersion.objects.select_for_update(),
                    model_id=_parse_uuid(model_id),
                    pk=_parse_uuid(model_version_id, field="model_version_id"),
                )
                version.delete()
        except ProtectedError as error:
            raise ModelConflict("La versión del modelo tiene vínculos registrados.") from error
        return Response(status=status.HTTP_204_NO_CONTENT)


class DatasetLinkedModelListView(ModelAPIView):
    @extend_schema(
        tags=["Datasets"],
        parameters=[
            OpenApiParameter("dataset_id", OpenApiTypes.INT64, OpenApiParameter.PATH),
            *CURSOR_PARAMS,
        ],
        responses={
            200: cursor_page("DatasetLinkedModelPage", DatasetLinkedModelVersionSerializer),
            **problem_responses(400, 401, 403, 404),
        },
    )
    def get(self, request, dataset_id):
        dataset = get_object_or_404(Dataset, pk=_parse_dataset_id(dataset_id))
        links = ModelVersionDatasetVersion.objects.filter(dataset_version__dataset=dataset)
        versions = (
            ModelVersion.objects.filter(pk__in=links.values("model_version"))
            .select_related("model")
            .prefetch_related(
                Prefetch(
                    "dataset_usages",
                    queryset=links.select_related("dataset_version").order_by(
                        "dataset_version__version_number"
                    ),
                    to_attr="dataset_links",
                )
            )
        )
        page, next_cursor = keyset_page(
            versions,
            request.query_params,
            salt="biogestor.dataset-models.cursor",
            scope=(dataset.pk,),
        )
        return Response(
            {
                "items": DatasetLinkedModelVersionSerializer(page, many=True).data,
                "next_cursor": next_cursor,
            }
        )
