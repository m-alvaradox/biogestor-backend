from collections.abc import Mapping

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.catalogs.models import CatalogEntry

from .models import Role, User
from .serializers import UserListSerializer


class AdministrativeUserSerializer(UserListSerializer):
    dept = serializers.SerializerMethodField()
    username = serializers.CharField(source="account.username", read_only=True, allow_null=True)
    is_superuser = serializers.BooleanField(
        source="account.is_superuser", read_only=True, default=False
    )
    department_id = serializers.UUIDField(read_only=True, allow_null=True)
    last_login = serializers.DateTimeField(
        source="account.last_login", read_only=True, allow_null=True
    )

    class Meta(UserListSerializer.Meta):
        fields = [
            *UserListSerializer.Meta.fields,
            "username",
            "is_superuser",
            "department_id",
            "last_login",
        ]

    @extend_schema_field(serializers.CharField)
    def get_dept(self, profile):
        if profile.department_id:
            return profile.department.name
        return profile.dept


class AdministrativeUserListSerializer(serializers.Serializer):
    items = AdministrativeUserSerializer(many=True)


class AccountInputSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            unknown_fields = data.keys() - self.fields.keys()
            if unknown_fields:
                raise serializers.ValidationError(
                    {name: ["Este campo no se admite."] for name in sorted(unknown_fields)}
                )
        return super().to_internal_value(data)


class AccountUpdateSerializer(AccountInputSerializer):
    username = serializers.CharField(max_length=150)
    name = serializers.CharField(max_length=150)
    email = serializers.EmailField(
        max_length=254, required=False, allow_null=True, allow_blank=True
    )
    role = serializers.PrimaryKeyRelatedField(queryset=Role.objects.all())
    department_id = serializers.PrimaryKeyRelatedField(
        source="department",
        queryset=CatalogEntry.objects.filter(category=CatalogEntry.Category.DEPARTMENT),
        pk_field=serializers.UUIDField(),
        required=False,
        allow_null=True,
    )

    def validate_email(self, value):
        return value or None


class AccountPasswordSerializer(AccountInputSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=1024)


class AccountCreateSerializer(AccountUpdateSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=1024)
    status = serializers.ChoiceField(
        choices=User.UserStatus.choices, default=User.UserStatus.ACTIVE
    )
