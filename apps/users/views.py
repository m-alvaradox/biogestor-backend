from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    PolymorphicProxySerializer,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import serializers, status
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.parsers import JSONParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from apps.audit.models import AuditAction
from apps.audit.service import record_event
from apps.core.problems import ProblemDetailsMixin
from apps.core.schema import DetailErrorSerializer, problem_responses

from .account_management import (
    create_account,
    set_account_active,
    set_account_password,
    update_account,
)
from .account_serializers import (
    AccountCreateSerializer,
    AccountPasswordSerializer,
    AccountUpdateSerializer,
    AdministrativeUserListSerializer,
    AdministrativeUserSerializer,
)
from .authentication import get_profile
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


class UserListView(ProblemDetailsMixin, ListAPIView):
    serializer_class = UserListSerializer
    pagination_class = None
    problem_resource = "User"

    def _uses_owner_selector(self):
        return self.request.method != "POST" and self.request.query_params.get("scope") != "admin"

    def get_permissions(self):
        permission = CanSelectOwners if self._uses_owner_selector() else IsAdministrator
        return [IsAuthenticated(), permission()]

    def handle_exception(self, error):
        if self._uses_owner_selector():
            return ListAPIView.handle_exception(self, error)
        return super().handle_exception(error)

    def get_queryset(self):
        return User.objects.filter(status=User.UserStatus.ACTIVE).order_by("name")

    def get_serializer_class(self):
        if getattr(self.request.user, "is_superuser", False):
            return UserListSerializer
        return UserSummarySerializer

    @extend_schema(
        tags=["Usuarios"],
        summary="Listar perfiles o consultar el directorio administrativo",
        description=(
            "El selector devuelve un arreglo de perfiles activos. Los roles delegados "
            "necesitan permiso de creación o edición de datasets o modelos y reciben "
            "solo ID y nombre. Con scope=admin, el superusuario recibe un objeto con "
            "items y puede consultar también perfiles inactivos."
        ),
        parameters=[OpenApiParameter("scope", str, enum=["admin"], required=False)],
        responses={
            200: PolymorphicProxySerializer(
                component_name="UserDirectory",
                serializers=[
                    inline_serializer(
                        "OwnerSelectorItem",
                        fields={
                            "id": serializers.IntegerField(),
                            "name": serializers.CharField(),
                            "email": serializers.EmailField(allow_null=True, required=False),
                            "role": serializers.CharField(required=False),
                            "dept": serializers.CharField(allow_blank=True, required=False),
                            "status": serializers.ChoiceField(
                                choices=User.UserStatus.choices, required=False
                            ),
                        },
                        many=True,
                    ),
                    AdministrativeUserListSerializer(),
                ],
                resource_type_field_name=None,
                many=False,
            ),
            (401, "application/json"): DetailErrorSerializer,
            (403, "application/json"): DetailErrorSerializer,
            **problem_responses(401, 403),
        },
    )
    def get(self, request):
        if self._uses_owner_selector():
            return super().get(request)
        users = User.objects.select_related("account", "department").order_by("name", "pk")
        return Response(AdministrativeUserListSerializer({"items": users}).data)

    @extend_schema(
        tags=["Usuarios"],
        summary="Crear una cuenta (solo superusuario)",
        request=AccountCreateSerializer,
        responses={
            201: AdministrativeUserSerializer,
            **problem_responses(401, 403, 422),
        },
    )
    def post(self, request):
        serializer = AccountCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = create_account(request.user, serializer.validated_data)
        return Response(AdministrativeUserSerializer(profile).data, status=status.HTTP_201_CREATED)


class AccountAdministrationView(ProblemDetailsMixin, GenericAPIView):
    serializer_class = AdministrativeUserSerializer
    permission_classes = [IsAuthenticated, IsAdministrator]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    problem_resource = "User"
    queryset = User.objects.select_related("account", "department")


@extend_schema(tags=["Usuarios"])
class UserDetailView(AccountAdministrationView):
    @extend_schema(
        summary="Consultar una cuenta (solo superusuario)",
        responses={200: AdministrativeUserSerializer, **problem_responses(401, 403, 404)},
    )
    def get(self, request, pk):
        return Response(self.get_serializer(self.get_object()).data)

    @extend_schema(
        summary="Editar una cuenta (solo superusuario)",
        request=AccountUpdateSerializer,
        responses={
            200: AdministrativeUserSerializer,
            **problem_responses(401, 403, 404, 422),
        },
    )
    def patch(self, request, pk):
        serializer = AccountUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        profile = update_account(request.user, pk, serializer.validated_data)
        return Response(self.get_serializer(profile).data)


class UserStateView(AccountAdministrationView):
    def post(self, request, pk):
        profile = set_account_active(request.user, pk, self.active)
        return Response(self.get_serializer(profile).data)


@extend_schema_view(
    post=extend_schema(
        tags=["Usuarios"],
        summary="Activar una cuenta (solo superusuario)",
        request=None,
        responses={200: AdministrativeUserSerializer, **problem_responses(401, 403, 404)},
    )
)
class UserActivateView(UserStateView):
    active = True


@extend_schema_view(
    post=extend_schema(
        tags=["Usuarios"],
        summary="Desactivar una cuenta (solo superusuario)",
        request=None,
        responses={200: AdministrativeUserSerializer, **problem_responses(401, 403, 404, 409)},
    )
)
class UserDeactivateView(UserStateView):
    active = False


@extend_schema(tags=["Usuarios"])
class UserSetPasswordView(AccountAdministrationView):
    @extend_schema(
        summary="Establecer contraseña (solo superusuario)",
        request=AccountPasswordSerializer,
        responses={204: None, **problem_responses(401, 403, 404, 409, 422)},
    )
    def post(self, request, pk):
        serializer = AccountPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        set_account_password(request.user, pk, serializer.validated_data["password"])
        return Response(status=status.HTTP_204_NO_CONTENT)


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
            record_event(actor=get_profile(request.user), action=AuditAction.CREATED, resource=role)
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
            record_event(actor=get_profile(request.user), action=AuditAction.UPDATED, resource=role)
        return Response(RoleSerializer(role).data)
