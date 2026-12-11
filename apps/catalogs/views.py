from uuid import UUID

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ParseError
from rest_framework.generics import GenericAPIView
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from apps.core.problems import ProblemDetailsMixin
from apps.users.permissions import HasRolePermission, Resource

from .models import CatalogEntry
from .serializers import CatalogEntrySerializer


class CatalogEntryListView(ProblemDetailsMixin, GenericAPIView):
    permission_classes = [IsAuthenticated, HasRolePermission]
    permission_resource = Resource.CATALOGS
    problem_resource = "CatalogEntry"
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    queryset = CatalogEntry.objects.all()

    def get(self, request, category):
        if category not in {
            CatalogEntry.Category.MODEL_TYPE,
            CatalogEntry.Category.MODEL_SUBTYPE,
            CatalogEntry.Category.MODEL_STATUS,
        }:
            raise ParseError("La categoría de catálogo no está disponible.")

        include_inactive = request.query_params.get("include_inactive", "false")
        if include_inactive not in {"true", "false"}:
            raise ParseError("include_inactive debe ser true o false.")

        queryset = self.get_queryset().filter(category=category)
        if include_inactive == "false":
            queryset = queryset.filter(is_active=True)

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
