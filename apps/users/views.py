from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.parsers import JSONParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from apps.core.problems import ProblemDetailsMixin
from apps.core.schema import problem_responses

from .models import Permission, Role, User
from .permissions import DEFAULT_DENIED_MESSAGE, IsAdministrator, Operation, Resource, can_any
from .serializers import (
    PermissionSerializer,
    RoleSerializer,
    UserListSerializer,
    UserSummarySerializer,
)

# Forms that pick a responsible user: registering or editing datasets and models.
OWNER_SELECTOR_GRANTS = (
    (Resource.DATASETS, Operation.CREATE),
    (Resource.DATASETS, Operation.UPDATE),
    (Resource.MODELS, Operation.CREATE),
    (Resource.MODELS, Operation.UPDATE),
)


class CanSelectOwners(BasePermission):
    """The owner selector is available to profiles that can register or edit assets."""

    message = DEFAULT_DENIED_MESSAGE

    def has_permission(self, request, view):
        return can_any(request.user, OWNER_SELECTOR_GRANTS)


@extend_schema_view(
    get=extend_schema(
        tags=["Usuarios"],
        summary="Listar perfiles activos (selector de responsables)",
        description=(
            "Requiere el superusuario o un rol que pueda crear o editar datasets o modelos. "
            "Los roles delegados reciben el ID y el nombre de cada perfil."
        ),
    )
)
class UserListView(ListAPIView):
    queryset = User.objects.filter(status=User.UserStatus.ACTIVE).order_by("name")
    serializer_class = UserListSerializer
    pagination_class = None
    permission_classes = [IsAuthenticated, CanSelectOwners]

    def get_serializer_class(self):
        if getattr(self.request.user, "is_superuser", False):
            return UserListSerializer
        return UserSummarySerializer


ROLE_EXAMPLE = OpenApiExample(
    "Rol",
    value={
        "code": "data_engineer",
        "name": "Ingeniero de datos",
        "description": "Registra datasets y sus versiones.",
        "is_active": True,
        "permissions": ["dataset_versions.create", "datasets.create", "datasets.view"],
    },
)


class AdministrationView(ProblemDetailsMixin, GenericAPIView):
    permission_classes = [IsAuthenticated, IsAdministrator]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    problem_resource = "Role"


@extend_schema(tags=["Roles y permisos"])
class PermissionListView(AdministrationView):
    @extend_schema(
        summary="Listar los permisos asignables (solo administrador)",
        operation_id="permissions_list",
        responses={
            200: inline_serializer("PermissionList", {"items": PermissionSerializer(many=True)}),
            **problem_responses(401, 403),
        },
    )
    def get(self, request):
        permissions = Permission.objects.order_by("resource", "operation")
        return Response({"items": PermissionSerializer(permissions, many=True).data})


@extend_schema(tags=["Roles y permisos"])
class RoleListView(AdministrationView):
    serializer_class = RoleSerializer

    @extend_schema(
        summary="Listar los roles (solo administrador)",
        operation_id="roles_list",
        responses={
            200: inline_serializer("RoleList", {"items": RoleSerializer(many=True)}),
            **problem_responses(401, 403),
        },
    )
    def get(self, request):
        roles = Role.objects.prefetch_related("permissions").order_by("name")
        return Response({"items": RoleSerializer(roles, many=True).data})

    @extend_schema(
        summary="Crear un rol (solo administrador)",
        request=RoleSerializer,
        responses={201: RoleSerializer, **problem_responses(401, 403, 422)},
        examples=[ROLE_EXAMPLE],
    )
    def post(self, request):
        serializer = RoleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            role = serializer.save()
        return Response(RoleSerializer(role).data, status=201)


@extend_schema(
    tags=["Roles y permisos"],
    parameters=[OpenApiParameter("code", str, OpenApiParameter.PATH)],
)
class RoleDetailView(AdministrationView):
    serializer_class = RoleSerializer

    @extend_schema(
        summary="Consultar un rol (solo administrador)",
        responses={200: RoleSerializer, **problem_responses(401, 403, 404)},
    )
    def get(self, request, code):
        return Response(RoleSerializer(get_object_or_404(Role, pk=code)).data)

    @extend_schema(
        summary="Actualizar un rol y sus permisos (solo administrador)",
        description=(
            "permissions reemplaza el conjunto completo. El cambio aplica en la siguiente "
            "petición de los perfiles con este rol."
        ),
        request=RoleSerializer,
        responses={200: RoleSerializer, **problem_responses(401, 403, 404, 422)},
        examples=[
            OpenApiExample(
                "Permisos",
                value={"permissions": ["datasets.view", "models.view"]},
                request_only=True,
            ),
            OpenApiExample("Desactivar", value={"is_active": False}, request_only=True),
        ],
    )
    def patch(self, request, code):
        with transaction.atomic():
            role = get_object_or_404(Role.objects.select_for_update(), pk=code)
            serializer = RoleSerializer(role, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            role = serializer.save()
        return Response(RoleSerializer(role).data)
