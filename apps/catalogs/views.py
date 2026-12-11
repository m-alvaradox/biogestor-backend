from uuid import UUID

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema, inline_serializer
from rest_framework.exceptions import APIException, ParseError
from rest_framework.generics import GenericAPIView
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from apps.core.problems import ProblemDetailsMixin
from apps.core.schema import problem_responses
from apps.ml_models.catalog_defaults import LEGACY_MODEL_TYPE_IDS
from apps.users.permissions import HasRolePermission, Resource

from .models import CatalogEntry
from .serializers import CatalogEntrySerializer, QuickCatalogEntrySerializer

SELECTOR_CATEGORIES = {
    CatalogEntry.Category.DATASET_TYPE,
    CatalogEntry.Category.DATASET_STATUS,
    CatalogEntry.Category.MODEL_TYPE,
    CatalogEntry.Category.MODEL_SUBTYPE,
    CatalogEntry.Category.MODEL_STATUS,
}


class CatalogNameConflict(APIException):
    status_code = 409
    default_detail = "Ya existe una etiqueta con ese nombre en esta categoría."


@extend_schema(
    tags=["Catálogos"],
    parameters=[
        OpenApiParameter("category", str, OpenApiParameter.PATH, enum=sorted(SELECTOR_CATEGORIES))
    ],
)
class CatalogEntryListView(ProblemDetailsMixin, GenericAPIView):
    permission_classes = [IsAuthenticated, HasRolePermission]
    permission_resource = Resource.CATALOGS
    problem_resource = "CatalogEntry"
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    queryset = CatalogEntry.objects.all()

    @extend_schema(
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
        if category not in SELECTOR_CATEGORIES:
            raise ParseError("La categoría de catálogo no está disponible.")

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
        request=QuickCatalogEntrySerializer,
        responses={201: CatalogEntrySerializer, **problem_responses(400, 401, 403, 409, 422)},
    )
    def post(self, request, category):
        if category not in SELECTOR_CATEGORIES:
            raise ParseError("La categoría de catálogo no está disponible.")
        serializer = QuickCatalogEntrySerializer(data=request.data, context={"category": category})
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        candidates = CatalogEntry.objects.filter(
            category=category, name=values["name"], parent_id=values.get("parent_id")
        )
        if candidates.exists():
            raise CatalogNameConflict()
        try:
            with transaction.atomic():
                entry = CatalogEntry.objects.create(category=category, **values)
        except IntegrityError as error:
            if not candidates.exists():
                raise
            raise CatalogNameConflict() from error
        return Response(CatalogEntrySerializer(entry).data, status=201)
