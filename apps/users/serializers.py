from django.core.validators import RegexValidator
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from .models import Permission, Role, User
from .permissions import effective_permission_codes


class UserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "name"]


class UserListSerializer(serializers.ModelSerializer):
    role = serializers.CharField(source="role_id", read_only=True)

    class Meta:
        model = User
        fields = ["id", "name", "email", "role", "dept", "status"]


class CurrentUserSerializer(serializers.ModelSerializer):
    """Own profile, with the effective permissions the frontend uses for guards and menus."""

    role = serializers.CharField(source="role_id", read_only=True)
    is_superuser = serializers.BooleanField(source="account.is_superuser", read_only=True)
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "name", "email", "role", "dept", "is_superuser", "permissions"]

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_permissions(self, profile):
        return effective_permission_codes(profile.account)


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(trim_whitespace=False)


class PermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Permission
        fields = ["code", "name", "resource", "operation"]


ROLE_CODE_PATTERN = r"\A[a-z][a-z0-9_]{1,29}\Z"


class RoleSerializer(serializers.ModelSerializer):
    """Role with its granted permission codes. PATCH replaces the whole set of permissions."""

    code = serializers.CharField(
        max_length=30,
        validators=[
            RegexValidator(
                ROLE_CODE_PATTERN,
                "Usa de 2 a 30 caracteres: minúsculas, números o guion bajo, "
                "empezando por una letra.",
            ),
            UniqueValidator(Role.objects.all(), "Ya existe un rol con ese código."),
        ],
    )
    name = serializers.CharField(
        max_length=100,
        validators=[UniqueValidator(Role.objects.all(), "Ya existe un rol con ese nombre.")],
    )
    permissions = serializers.SlugRelatedField(
        many=True,
        slug_field="code",
        queryset=Permission.objects.all(),
        required=False,
        error_messages={"does_not_exist": "El permiso {value} no existe."},
    )

    class Meta:
        model = Role
        fields = [
            "code",
            "name",
            "description",
            "is_active",
            "permissions",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def validate_code(self, value):
        if self.instance is not None and value != self.instance.code:
            raise serializers.ValidationError("El código del rol no se puede cambiar.")
        return value
