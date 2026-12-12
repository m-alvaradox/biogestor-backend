from datetime import UTC

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import RegexValidator
from drf_spectacular.utils import OpenApiTypes, extend_schema_field
from rest_framework import serializers

from apps.catalogs.models import CatalogEntry
from apps.core.serializers import JsonTextField
from apps.datasets.validators import (
    validate_checksum,
    validate_storage_uri,
    validate_version_label,
)
from apps.users.models import User

from .catalog_defaults import LEGACY_MODEL_TYPE_IDS, find_model_type, legacy_subtype
from .models import (
    MODEL_STATUS_CODES,
    MODEL_STATUS_IDS,
    SHORT_TEXT_PATTERN,
    SLUG_PATTERN,
    Model,
    ModelVersion,
    ModelVersionDatasetVersion,
)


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
    type = serializers.ChoiceField(choices=Model.Type.choices, required=False)
    type_id = serializers.UUIDField(required=False)
    subtype_id = serializers.UUIDField(required=False, allow_null=True)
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

    def validate(self, attrs):
        legacy_code = attrs.get("type")
        historical_alias_id = None
        if legacy_code is not None:
            unclassified = find_model_type(CatalogEntry.objects, "unclassified")
            historical_alias_id = unclassified.pk if unclassified is not None else None
            if "type_id" not in attrs:
                if unclassified is None:
                    raise serializers.ValidationError({"type_id": ["Indica un tipo del catálogo."]})
                attrs["type_id"] = unclassified.pk
                if self.instance is not None:
                    current = self.instance.type_entry_id
                    if legacy_subtype(CatalogEntry.objects, current, legacy_code) is not None:
                        attrs["type_id"] = current
            legacy_entry = legacy_subtype(CatalogEntry.objects, attrs["type_id"], legacy_code)
            if legacy_entry is None:
                raise serializers.ValidationError({"type_id": ["No corresponde al type indicado."]})
            if "subtype_id" in attrs and attrs["subtype_id"] != legacy_entry.pk:
                raise serializers.ValidationError(
                    {"subtype_id": ["No corresponde al type indicado."]}
                )
            attrs["subtype_id"] = legacy_entry.pk

        type_was_provided = "type" in attrs or "type_id" in attrs
        subtype_was_provided = "subtype_id" in attrs

        type_entry = None
        historical_alias = False
        if "type_id" in attrs:
            type_entry = CatalogEntry.objects.filter(
                pk=attrs["type_id"],
                category=CatalogEntry.Category.MODEL_TYPE,
            ).first()
            if type_entry is None:
                raise serializers.ValidationError(
                    {"type_id": ["Debe pertenecer al catálogo model_type."]}
                )
        if type_entry is not None:
            historical_alias = type_entry.pk == historical_alias_id
            inactive = not type_entry.is_active or type_entry.pk in LEGACY_MODEL_TYPE_IDS
            retained = self.instance is not None and self.instance.type_entry_id == type_entry.pk
            if inactive and not historical_alias and not retained:
                raise serializers.ValidationError(
                    {"type_id": ["El tipo seleccionado está inactivo."]}
                )
            attrs["type_entry_id"] = type_entry.pk

        if not type_was_provided and (self.instance is None or not self.partial):
            raise serializers.ValidationError({"type_id": ["Indica type_id o type."]})

        subtype_entry = None
        if subtype_was_provided and attrs["subtype_id"] is not None:
            subtype_entry = CatalogEntry.objects.filter(
                pk=attrs["subtype_id"],
                category=CatalogEntry.Category.MODEL_SUBTYPE,
            ).first()
            if subtype_entry is None:
                raise serializers.ValidationError(
                    {"subtype_id": ["Debe pertenecer al catálogo model_subtype."]}
                )
            effective_type_id = (
                type_entry.pk if type_entry is not None else self.instance.type_entry_id
            )
            if subtype_entry.parent_id != effective_type_id:
                raise serializers.ValidationError(
                    {"subtype_id": ["El subtipo no pertenece al tipo seleccionado."]}
                )
            if (
                not subtype_entry.is_active
                and not historical_alias
                and (self.instance is None or self.instance.subtype_entry_id != subtype_entry.pk)
            ):
                raise serializers.ValidationError(
                    {"subtype_id": ["El subtipo seleccionado está inactivo."]}
                )
            attrs["subtype_entry_id"] = subtype_entry.pk
        elif subtype_was_provided:
            attrs["subtype_entry_id"] = None

        if (
            type_entry is not None
            and self.instance is not None
            and self.instance.type_entry_id != type_entry.pk
            and not subtype_was_provided
            and self.instance.subtype_entry_id
        ):
            subtype = self.instance.subtype_entry
            if subtype.parent_id != type_entry.pk:
                raise serializers.ValidationError(
                    {
                        "subtype_id": [
                            "El subtipo vigente no pertenece al nuevo tipo; "
                            "reemplázalo o envía null."
                        ]
                    }
                )

        attrs.pop("type_id", None)
        attrs.pop("subtype_id", None)
        if (
            legacy_code is None
            and self.instance is not None
            and any(
                field in attrs and getattr(self.instance, field) != attrs[field]
                for field in ("type_entry_id", "subtype_entry_id")
            )
        ):
            attrs["type"] = None
        return attrs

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
    type_id = serializers.UUIDField(source="type_entry_id", read_only=True)
    subtype_id = serializers.UUIDField(source="subtype_entry_id", read_only=True)
    type_name = serializers.CharField(source="type_entry.name", read_only=True)
    subtype_name = serializers.CharField(
        source="subtype_entry.name", read_only=True, allow_null=True
    )
    created_at = serializers.SerializerMethodField()

    class Meta:
        model = Model
        fields = (
            "id",
            "slug",
            "name",
            "type",
            "type_id",
            "subtype_id",
            "type_name",
            "subtype_name",
            "description",
            "owner_id",
            "created_at",
        )

    @extend_schema_field(OpenApiTypes.DATETIME)
    def get_created_at(self, model):
        created_at = model.created_at.astimezone(UTC)
        return created_at.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for field in ("description", "owner_id"):
            if data[field] is None:
                del data[field]
        return data


class LinkedDatasetUsageSerializer(serializers.Serializer):
    dataset_version_id = serializers.UUIDField(read_only=True)
    dataset_version_number = serializers.IntegerField(
        source="dataset_version.version_number", read_only=True
    )
    dataset_version_label = serializers.CharField(
        source="dataset_version.version_label", read_only=True
    )
    usage_type = serializers.CharField(read_only=True)


class LinkedDatasetSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)


class DatasetUsageReadSerializer(LinkedDatasetUsageSerializer):
    dataset = LinkedDatasetSerializer(source="dataset_version.dataset", read_only=True)


class ModelVersionSerializer(serializers.ModelSerializer):
    model_id = serializers.UUIDField(read_only=True)
    status_id = serializers.UUIDField(source="status_entry_id", read_only=True)
    created_by_id = serializers.IntegerField(read_only=True)
    created_at = serializers.DateTimeField(default_timezone=UTC, read_only=True)
    dataset_usages = DatasetUsageReadSerializer(many=True, read_only=True)

    class Meta:
        model = ModelVersion
        fields = (
            "id",
            "model_id",
            "version_number",
            "version_label",
            "algorithm",
            "status",
            "status_id",
            "metrics",
            "parameters",
            "artifact_uri",
            "checksum",
            "created_by_id",
            "created_at",
            "dataset_usages",
        )


class LinkedModelSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)


class DatasetLinkedModelVersionSerializer(serializers.ModelSerializer):
    created_at = serializers.DateTimeField(default_timezone=UTC, read_only=True)
    status_id = serializers.UUIDField(source="status_entry_id", read_only=True)
    model = LinkedModelSerializer(read_only=True)
    dataset_usages = LinkedDatasetUsageSerializer(source="dataset_links", many=True, read_only=True)

    class Meta:
        model = ModelVersion
        fields = (
            "id",
            "version_number",
            "version_label",
            "status",
            "status_id",
            "created_at",
            "model",
            "dataset_usages",
        )


class DatasetUsageWriteSerializer(serializers.Serializer):
    dataset_version_id = serializers.UUIDField()
    usage_type = serializers.ChoiceField(choices=ModelVersionDatasetVersion.UsageType.choices)


class ModelVersionWriteSerializer(serializers.Serializer):
    version_number = serializers.IntegerField(
        required=False,
        min_value=1,
        max_value=2_147_483_647,
    )
    version_label = serializers.CharField(
        required=False,
        max_length=100,
        trim_whitespace=True,
        validators=[validate_version_label],
    )
    algorithm = JsonTextField(
        required=False,
        allow_null=True,
        max_length=160,
        trim_whitespace=False,
        validators=[RegexValidator(SHORT_TEXT_PATTERN, "Quita los espacios en los extremos.")],
    )
    status_id = serializers.UUIDField(
        required=False, default=MODEL_STATUS_IDS[ModelVersion.Status.EXPERIMENTAL]
    )
    artifact_uri = JsonTextField(
        max_length=2048, trim_whitespace=False, validators=[validate_storage_uri]
    )
    checksum = JsonTextField(
        required=False,
        allow_null=True,
        max_length=64,
        trim_whitespace=False,
        validators=[validate_checksum],
    )
    dataset_usages = DatasetUsageWriteSerializer(many=True, allow_empty=False)

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError({"non_field_errors": ["Se requiere un objeto JSON."]})
        unknown = data.keys() - self.fields.keys()
        if unknown:
            raise serializers.ValidationError(
                {
                    field: ["Campo no admitido al registrar una versión."]
                    for field in sorted(unknown)
                }
            )
        return super().to_internal_value(data)

    def validate_dataset_usages(self, usages):
        ids = {usage["dataset_version_id"] for usage in usages}
        if len(ids) != len(usages):
            raise serializers.ValidationError(
                "Cada versión de dataset solo puede aparecer una vez."
            )
        if not any(
            usage["usage_type"] == ModelVersionDatasetVersion.UsageType.TRAINING for usage in usages
        ):
            raise serializers.ValidationError("Incluye al menos un dataset de entrenamiento.")
        return usages

    def validate(self, attrs):
        if "version_number" not in attrs and "version_label" not in attrs:
            raise serializers.ValidationError(
                {"non_field_errors": ["Indica version_number o version_label."]}
            )
        status_id = attrs.pop("status_id")
        if not CatalogEntry.objects.filter(
            pk=status_id, category=CatalogEntry.Category.MODEL_STATUS, is_active=True
        ).exists():
            raise serializers.ValidationError(
                {"status_id": ["Selecciona un estado activo del catálogo model_status."]}
            )
        attrs["status_entry_id"] = status_id
        attrs["status"] = MODEL_STATUS_CODES.get(status_id)
        try:
            validate_storage_uri(
                attrs["artifact_uri"],
                attrs.get("version_number"),
            )
        except DjangoValidationError as error:
            raise serializers.ValidationError({"artifact_uri": error.messages}) from error
        return attrs
