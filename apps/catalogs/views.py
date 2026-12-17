from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, RestrictedError
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiTypes,
    extend_schema,
    inline_serializer,
)
from rest_framework.exceptions import APIException, ParseError
from rest_framework.generics import GenericAPIView
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from apps.core.problems import ProblemDetailsMixin
from apps.core.schema import problem_responses
from apps.ml_models.catalog_defaults import LEGACY_MODEL_TYPE_IDS
from apps.users.authentication import get_profile
from apps.users.permissions import (
    HasActiveProfile,
    HasRolePermission,
    IsAdministrator,
    Operation,
    Resource,
)

from .models import CatalogEntry, OrganizationSettings
from .protection import DEFAULT_LABEL_IDS, SYSTEM_LABEL_IDS
from .serializers import (
    CatalogEntrySerializer,
    CatalogEntryUpdateSerializer,
    OrganizationSettingsSerializer,
    QuickCatalogEntrySerializer,
)

CATEGORIES = set(CatalogEntry.Category.values)
DEFAULT_ORGANIZATION_NAME = "BioDynamics"

CATEGORY_PARAMETER = OpenApiParameter(
    "category", str, OpenApiParameter.PATH, enum=sorted(CATEGORIES)
)
ENTRY_EXAMPLE = OpenApiExample(
    "Etiqueta",
    value={
        "id": "3892240b-f81e-54d1-b37c-b14c849cd7b9",
        "category": "model_subtype",
        "name": "Clasificación",
        "parent_id": "0f1a1629-1c24-5e23-86ed-9f95bacaac69",
        "is_active": True,
        "sort_order": 10,
        "legacy_code": None,
    },
    response_only=True,
)


class CatalogNameConflict(APIException):
    status_code = 409
    default_detail = "Ya existe una etiqueta con ese nombre en esta categoría."


class CatalogLabelInUse(APIException):
    status_code = 409
    default_detail = (
        "La etiqueta está en uso. Desactívala para que no aparezca en nuevas asignaciones."
    )


class CatalogLabelProtected(APIException):
    status_code = 409
    default_detail = (
        "La etiqueta forma parte de la configuración inicial. Desactívala en lugar de eliminarla."
    )


def check_category(category):
    if category not in CATEGORIES:
        raise ParseError("La categoría de catálogo no está disponible.")


def is_in_use(entry):
    """Return True when any record or child label references ``entry``."""
    for relation in entry._meta.related_objects:
        if relation.one_to_many and getattr(entry, relation.get_accessor_name()).exists():
            return True
    return False


def name_taken(entry_id, category, name, parent_id):
    return (
        CatalogEntry.objects.filter(category=category, name=name, parent_id=parent_id)
        .exclude(pk=entry_id)
        .exists()
    )


class CatalogViewMixin(ProblemDetailsMixin):
    permission_resource = Resource.CATALOGS
    permission_operations = {"POST": Operation.CREATE_INLINE}
    permission_denied_messages = {
        Operation.CREATE_INLINE: "No tienes permiso para crear etiquetas desde los formularios."
    }
    problem_resource = "CatalogEntry"
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    queryset = CatalogEntry.objects.all()


@extend_schema(tags=["Catálogos"], parameters=[CATEGORY_PARAMETER])
class CatalogEntryListView(CatalogViewMixin, GenericAPIView):
    def get_permissions(self):
        # Selectors in authorized components read the catalogs; quick creation needs
        # catalogs.create_inline.
        if self.request.method == "POST":
            return [IsAuthenticated(), HasRolePermission()]
        return [IsAuthenticated(), HasActiveProfile()]

    @extend_schema(
        summary="Consultar las etiquetas de una categoría",
        description="Disponible para cualquier perfil activo (selectores de los formularios).",
        operation_id="catalogs_list",
        parameters=[
            OpenApiParameter("include_inactive", bool),
            OpenApiParameter("type_id", OpenApiTypes.UUID, description="Solo para model_subtype."),
        ],
        responses={
            200: inline_serializer(
                "CatalogEntryList", {"items": CatalogEntrySerializer(many=True)}
            ),
            **problem_responses(400, 401, 403, 404),
        },
    )
    def get(self, request, category):
        check_category(category)

        include_inactive = request.query_params.get("include_inactive", "false")
        if include_inactive not in {"true", "false"}:
            raise ParseError("include_inactive debe ser true o false.")

        queryset = self.get_queryset().filter(category=category)
        if include_inactive == "false":
            queryset = (
                queryset.filter(is_active=True)
                .exclude(pk__in=LEGACY_MODEL_TYPE_IDS)
                .exclude(parent_id__in=LEGACY_MODEL_TYPE_IDS)
            )

        type_id = request.query_params.get("type_id")
        if type_id is not None:
            if category != CatalogEntry.Category.MODEL_SUBTYPE:
                raise ParseError("type_id solo se admite para model_subtype.")
            try:
                parsed_type_id = UUID(type_id)
            except ValueError as error:
                raise ParseError("type_id debe ser un UUID canónico.") from error
            if str(parsed_type_id) != type_id:
                raise ParseError("type_id debe ser un UUID canónico.")
            get_object_or_404(
                CatalogEntry,
                pk=parsed_type_id,
                category=CatalogEntry.Category.MODEL_TYPE,
            )
            queryset = queryset.filter(parent_id=parsed_type_id)

        if set(request.query_params) - {"include_inactive", "type_id"}:
            raise ParseError("La consulta solo admite include_inactive y type_id.")

        entries = queryset.order_by("sort_order", "name", "id")
        return Response({"items": CatalogEntrySerializer(entries, many=True).data})

    @extend_schema(
        summary="Crear una etiqueta desde un formulario (creación rápida)",
        description="Requiere el permiso catalogs.create_inline.",
        request=QuickCatalogEntrySerializer,
        responses={201: CatalogEntrySerializer, **problem_responses(400, 401, 403, 409, 422)},
        examples=[
            OpenApiExample(
                "Subtipo",
                value={"name": "Transformer", "parent_id": "0f1a1629-1c24-5e23-86ed-9f95bacaac69"},
                request_only=True,
            ),
            ENTRY_EXAMPLE,
        ],
    )
    def post(self, request, category):
        check_category(category)
        serializer = QuickCatalogEntrySerializer(data=request.data, context={"category": category})
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        if name_taken(None, category, values["name"], values.get("parent_id")):
            raise CatalogNameConflict()
        try:
            with transaction.atomic():
                entry = CatalogEntry.objects.create(category=category, **values)
        except IntegrityError as error:
            if not name_taken(None, category, values["name"], values.get("parent_id")):
                raise
            raise CatalogNameConflict() from error
        return Response(CatalogEntrySerializer(entry).data, status=201)


@extend_schema(
    tags=["Catálogos"],
    parameters=[CATEGORY_PARAMETER, OpenApiParameter("id", OpenApiTypes.UUID, "path")],
)
class CatalogEntryDetailView(CatalogViewMixin, GenericAPIView):
    def get_permissions(self):
        if self.request.method in {"PATCH", "DELETE"}:
            return [IsAuthenticated(), IsAdministrator()]
        return [IsAuthenticated(), HasActiveProfile()]

    def get_entry(self, category, pk, *, lock=False):
        check_category(category)
        queryset = CatalogEntry.objects.select_for_update() if lock else CatalogEntry.objects
        return get_object_or_404(queryset, pk=pk, category=category)

    @extend_schema(
        summary="Consultar una etiqueta",
        operation_id="catalogs_retrieve",
        responses={200: CatalogEntrySerializer, **problem_responses(400, 401, 403, 404)},
        examples=[ENTRY_EXAMPLE],
    )
    def get(self, request, category, pk):
        return Response(CatalogEntrySerializer(self.get_entry(category, pk)).data)

    @extend_schema(
        summary="Actualizar una etiqueta (solo administrador)",
        description=(
            "Permite cambiar el nombre, el orden, el estado y el tipo padre "
            "de subtipos personalizados sin uso. "
            "Una etiqueta en uso se desactiva en lugar de eliminarse. Las etiquetas "
            "predeterminadas (estado Activo de datasets y Experimental de versiones) no se "
            "desactivan."
        ),
        request=CatalogEntryUpdateSerializer,
        responses={200: CatalogEntrySerializer, **problem_responses(400, 401, 403, 404, 409, 422)},
        examples=[
            OpenApiExample("Desactivar", value={"is_active": False}, request_only=True),
            OpenApiExample(
                "Renombrar y ordenar",
                value={"name": "Clasificación supervisada", "sort_order": 15},
                request_only=True,
            ),
            ENTRY_EXAMPLE,
        ],
    )
    def patch(self, request, category, pk):
        with transaction.atomic():
            entry = self.get_entry(category, pk, lock=True)
            serializer = CatalogEntryUpdateSerializer(entry, data=request.data)
            serializer.is_valid(raise_exception=True)
            values = serializer.validated_data

            if values.get("is_active") is False and entry.pk in DEFAULT_LABEL_IDS:
                raise CatalogLabelProtected(
                    "La etiqueta es el valor predeterminado de los registros nuevos "
                    "y no puede desactivarse."
                )
            parent_id = values.get("parent_id", entry.parent_id)
            if parent_id != entry.parent_id:
                if entry.pk in SYSTEM_LABEL_IDS:
                    raise CatalogLabelProtected(
                        "No se puede cambiar el tipo de un subtipo inicial."
                    )
                if is_in_use(entry):
                    raise CatalogLabelInUse("No se puede cambiar el tipo de un subtipo en uso.")
            name = values.get("name", entry.name)
            if name_taken(entry.pk, category, name, parent_id):
                raise CatalogNameConflict()

            for field, value in values.items():
                setattr(entry, field, value)
            try:
                with transaction.atomic():
                    entry.save()
            except IntegrityError as error:
                if not name_taken(entry.pk, category, name, parent_id):
                    raise
                raise CatalogNameConflict() from error
        return Response(CatalogEntrySerializer(entry).data)

    @extend_schema(
        summary="Eliminar una etiqueta sin uso (solo administrador)",
        description=(
            "Devuelve 409 si la etiqueta está referenciada por datasets, modelos, versiones "
            "o subtipos, o si forma parte de la configuración inicial."
        ),
        responses={204: None, **problem_responses(400, 401, 403, 404, 409)},
    )
    def delete(self, request, category, pk):
        with transaction.atomic():
            # The row lock makes concurrent inserts that reference the label wait.
            entry = self.get_entry(category, pk, lock=True)
            if entry.pk in SYSTEM_LABEL_IDS:
                raise CatalogLabelProtected()
            if is_in_use(entry):
                raise CatalogLabelInUse()
            try:
                with transaction.atomic():
                    entry.delete()
            except (ProtectedError, RestrictedError, IntegrityError) as error:
                raise CatalogLabelInUse() from error
        return Response(status=204)


@extend_schema(tags=["Configuración"])
class OrganizationSettingsView(ProblemDetailsMixin, GenericAPIView):
    permission_classes = [IsAuthenticated, IsAdministrator]
    problem_resource = "OrganizationSettings"
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    serializer_class = OrganizationSettingsSerializer

    def get_object(self):
        settings, _ = OrganizationSettings.objects.get_or_create(
            pk=1, defaults={"name": DEFAULT_ORGANIZATION_NAME}
        )
        return settings

    @extend_schema(
        summary="Consultar la configuración de la organización (solo administrador)",
        responses={200: OrganizationSettingsSerializer, **problem_responses(401, 403)},
    )
    def get(self, request):
        return Response(self.get_serializer(self.get_object()).data)

    @extend_schema(
        summary="Actualizar la configuración de la organización (solo administrador)",
        request=OrganizationSettingsSerializer,
        responses={200: OrganizationSettingsSerializer, **problem_responses(401, 403, 422)},
        examples=[OpenApiExample("Nombre", value={"name": "BioDynamics"}, request_only=True)],
    )
    def patch(self, request):
        serializer = self.get_serializer(self.get_object(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save(updated_by=get_profile(request.user))
        return Response(serializer.data)
