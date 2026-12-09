from datetime import UTC

from django.core.validators import RegexValidator
from rest_framework import serializers

from apps.users.models import User

from .models import SHORT_TEXT_PATTERN, SLUG_PATTERN, Model


class JsonTextField(serializers.CharField):
    def to_internal_value(self, data):
        if not isinstance(data, str) or "\0" in data:
            self.fail("invalid")
        try:
            data.encode("utf-8")
        except UnicodeEncodeError:
            self.fail("invalid")
        return super().to_internal_value(data)


class ProfileIdField(serializers.IntegerField):
    def to_internal_value(self, data):
        if type(data) is not int:
            self.fail("invalid")
        return super().to_internal_value(data)


class ModelWriteSerializer(serializers.Serializer):
    slug = JsonTextField(
        max_length=80,
        trim_whitespace=False,
        validators=[
            RegexValidator(
                SLUG_PATTERN, "Utiliza minúsculas ASCII, números y guiones entre bloques."
            )
        ],
    )
    name = JsonTextField(
        max_length=160,
        trim_whitespace=False,
        validators=[RegexValidator(SHORT_TEXT_PATTERN, "Quita los espacios en los extremos.")],
    )
    type = serializers.ChoiceField(choices=Model.Type.choices)
    category = serializers.ChoiceField(
        choices=Model.Category.choices, default=None, allow_null=True
    )
    description = JsonTextField(
        max_length=2000, trim_whitespace=False, default=None, allow_null=True
    )
    owner_id = ProfileIdField(min_value=1, max_value=2**63 - 1, default=None, allow_null=True)

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError({"non_field_errors": ["Se requiere un objeto JSON."]})
        unknown = data.keys() - self.fields.keys()
        if unknown:
            raise serializers.ValidationError(
                {field: ["Campo no admitido."] for field in sorted(unknown)}
            )
        return super().to_internal_value(data)

    def validate_slug(self, value):
        if self.instance is not None and self.instance.slug != value:
            raise serializers.ValidationError("El slug de un modelo registrado es permanente.")
        return value

    def validate_owner_id(self, value):
        if value is not None:
            owners = User.objects.select_for_update().filter(status=User.UserStatus.ACTIVE)
            if not owners.filter(pk=value).exists():
                raise serializers.ValidationError("El perfil indicado debe existir y estar activo.")
        return value

    def create(self, validated_data):
        return Model.objects.create(**validated_data)

    def update(self, instance, validated_data):
        if validated_data:
            for field, value in validated_data.items():
                setattr(instance, field, value)
            instance.save(update_fields=validated_data.keys())
        return instance


class ModelSerializer(serializers.ModelSerializer):
    owner_id = serializers.IntegerField(read_only=True)
    created_at = serializers.SerializerMethodField()

    class Meta:
        model = Model
        fields = ("id", "slug", "name", "type", "category", "description", "owner_id", "created_at")

    def get_created_at(self, model):
        created_at = model.created_at.astimezone(UTC)
        return created_at.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for field in ("category", "description", "owner_id"):
            if data[field] is None:
                del data[field]
        return data
