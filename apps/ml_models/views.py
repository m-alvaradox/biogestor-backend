import logging
from uuid import UUID

from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.urls import reverse
from rest_framework import status
from rest_framework.exceptions import APIException, NotAuthenticated, ParseError
from rest_framework.generics import GenericAPIView, get_object_or_404
from rest_framework.parsers import JSONParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from apps.core.pagination import keyset_page
from apps.core.problems import ProblemDetailsMixin
from apps.users.authentication import get_profile
from apps.users.models import User

from .models import Model
from .serializers import ModelSerializer, ModelWriteSerializer


class CanManageModels(BasePermission):
    message = "El catálogo de modelos requiere un perfil de administrador activo."

    def has_permission(self, request, view):
        profile = get_profile(request.user)
        if profile is None or not profile.is_active:
            raise NotAuthenticated()
        return profile.role == User.UserRole.ADMINISTRATOR


class ModelConflict(APIException):
    status_code = status.HTTP_409_CONFLICT


def _is_slug_conflict(error):
    cause = error.__cause__
    if connection.vendor == "sqlite":
        return str(cause) == f"UNIQUE constraint failed: {Model._meta.db_table}.slug"
    diagnostics = getattr(cause, "diag", None)
    return getattr(diagnostics, "constraint_name", None) == "ml_model_slug_unique"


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


class ModelListView(ModelAPIView):
    def get(self, request):
        page, next_cursor = keyset_page(
            self.get_queryset(), request.query_params, salt="biogestor.models.cursor"
        )
        return Response(
            {"items": ModelSerializer(page, many=True).data, "next_cursor": next_cursor}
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


class ModelDetailView(ModelAPIView):
    def get_object(self, *, lock=False):
        value = self.kwargs["model_id"]
        try:
            model_id = UUID(value)
            if str(model_id) != value:
                raise ValueError
        except ValueError as error:
            raise ParseError("model_id debe ser un UUID canónico.") from error
        queryset = self.get_queryset()
        if lock:
            queryset = queryset.select_for_update()
        model = get_object_or_404(queryset, pk=model_id)
        self.check_object_permissions(self.request, model)
        return model

    def get(self, request, model_id):
        return Response(ModelSerializer(self.get_object()).data)

    @transaction.atomic
    def _update(self, request, *, partial):
        model = self.get_object(lock=True)
        model = self._save_model(request, model, partial=partial)
        return Response(ModelSerializer(model).data)

    def put(self, request, model_id):
        return self._update(request, partial=False)

    def patch(self, request, model_id):
        return self._update(request, partial=True)

    def delete(self, request, model_id):
        try:
            with transaction.atomic():
                self.get_object(lock=True).delete()
        except ProtectedError as error:
            raise ModelConflict("El modelo tiene versiones registradas.") from error
        return Response(status=status.HTTP_204_NO_CONTENT)
