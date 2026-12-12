from datetime import UTC

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from drf_spectacular.utils import OpenApiTypes, extend_schema_field
from rest_framework import serializers

from apps.catalogs.defaults import DATASET_LABEL_CODES, dataset_label_id
from apps.catalogs.models import CatalogEntry
from apps.core.serializers import JsonTextField
from apps.users.models import User
from apps.users.serializers import UserSummarySerializer

from .models import Dataset, DatasetVersion
from .validators import (
    validate_checksum,
    validate_dataset_metadata,
    validate_metadata_object,
    validate_storage_uri,
    validate_version_label,
)


class DatasetListSerializer(serializers.ModelSerializer):
    owner = UserSummarySerializer(read_only=True)
    type_id = serializers.UUIDField(source="type_entry_id", read_only=True)
    status_id = serializers.UUIDField(source="status_entry_id", read_only=True)
    type_name = serializers.CharField(source="type_entry.name", read_only=True, default=None)
    status_name = serializers.CharField(source="status_entry.name", read_only=True, default=None)

    class Meta:
        model = Dataset
        fields = [
            "id",
            "name",
            "type",
            "type_id",
            "type_name",
            "status",
            "status_id",
            "status_name",
            "owner",
            "created_at",
        ]


class DatasetStorageSerializer(serializers.ModelSerializer):
    s3_uri = serializers.CharField(
        source="storage_uri",
        required=False,
        allow_null=True,
        max_length=2048,
        trim_whitespace=False,
        validators=[validate_storage_uri],
    )

    class Meta:
        model = Dataset
        fields = ["s3_uri", "file_format", "size_bytes", "file_count"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["s3_uri"] = (
            instance.storage_uri if instance.storage_uri is not None else instance.s3_uri
        )
        return data


class DatasetCreateSerializer(serializers.ModelSerializer):
    type = serializers.ChoiceField(choices=Dataset.DatasetType.choices, required=False)
    type_id = serializers.UUIDField(source="type_entry_id", required=False)
    status_id = serializers.UUIDField(source="status_entry_id", required=False, allow_null=True)
    type_name = serializers.CharField(source="type_entry.name", read_only=True, default=None)
    status_name = serializers.CharField(source="status_entry.name", read_only=True, default=None)
    owner = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(),
        required=False,
        allow_null=True,
    )
    storage = DatasetStorageSerializer(source="*", required=False)
    storage_uri = serializers.CharField(
        required=False,
        allow_null=True,
        max_length=2048,
        trim_whitespace=False,
        validators=[validate_storage_uri],
    )
    metadata = serializers.JSONField(required=False, validators=[validate_dataset_metadata])
    metadata_types = serializers.JSONField(required=False)

    class Meta:
        model = Dataset
        fields = [
            "id",
            "name",
            "type",
            "type_id",
            "type_name",
            "status",
            "status_id",
            "status_name",
            "owner",
            "created_at",
            "description",
            "metadata",
            "metadata_types",
            "storage_uri",
            "species",
            "farm",
            "pool",
            "capture_date",
            "license",
            "type_metadata",
            "storage",
        ]

        read_only_fields = ["id", "created_at"]

    def validate_capture_date(self, value):
        if value and value > timezone.localdate():
            raise serializers.ValidationError("La fecha de captura no puede ser futura.")

        return value

    def validate(self, attrs):
        if not self.partial and "type" not in attrs and "type_entry_id" not in attrs:
            raise serializers.ValidationError({"type": ["Indica type_id o type."]})
        if self.instance is None and "status" not in attrs and "status_entry_id" not in attrs:
            attrs["status"] = Dataset.Status.ACTIVE
        self.resolve_label(attrs, "type", CatalogEntry.Category.DATASET_TYPE)
        self.resolve_label(attrs, "status", CatalogEntry.Category.DATASET_STATUS)

        if self.instance is not None and "metadata" in attrs and "metadata_types" not in attrs:
            attrs["metadata_types"] = {
                key: kind
                for key, kind in self.instance.metadata_types.items()
                if key in attrs["metadata"]
            }

        storage_uri_present = "storage_uri" in self.initial_data
        nested_storage = self.initial_data.get("storage")
        nested_uri_present = isinstance(nested_storage, dict) and "s3_uri" in nested_storage

        if storage_uri_present and nested_uri_present:
            if self.initial_data["storage_uri"] != nested_storage["s3_uri"]:
                raise serializers.ValidationError(
                    {
                        "storage_uri": [
                            "No puede indicar dos referencias distintas.",
                        ]
                    }
                )

        effective_uri = attrs.get("storage_uri")
        if effective_uri is not None:
            attrs["s3_uri"] = effective_uri
        elif storage_uri_present or nested_uri_present:
            attrs["s3_uri"] = None

        if effective_uri and effective_uri.startswith("s3://"):
            duplicates = Dataset.objects.filter(s3_uri=effective_uri)
            if self.instance is not None:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                message = ["Ya existe un dataset con esta referencia de S3."]
                errors = (
                    {"storage_uri": message}
                    if storage_uri_present
                    else {"storage": {"s3_uri": message}}
                )
                raise serializers.ValidationError(errors)

        return attrs

    def resolve_label(self, attrs, field, category):
        entry_field = f"{field}_entry_id"
        if field not in attrs and entry_field not in attrs:
            return
        code = attrs.get(field)
        legacy_id = dataset_label_id(category, code) if code else None
        identifier = attrs.get(entry_field, legacy_id)
        error_field = f"{field}_id"
        if field in attrs and identifier != legacy_id:
            raise serializers.ValidationError(
                {error_field: ["La etiqueta no coincide con el código."]}
            )
        if identifier is not None:
            entry = CatalogEntry.objects.filter(pk=identifier, category=category).first()
            retained = self.instance and (
                getattr(self.instance, entry_field) == identifier
                or (legacy_id is not None and getattr(self.instance, field) == code)
            )
            if entry is None or (not entry.is_active and not retained):
                raise serializers.ValidationError(
                    {error_field: ["Selecciona una etiqueta activa."]}
                )
        attrs[entry_field] = identifier
        attrs[field] = DATASET_LABEL_CODES.get(identifier)

    def create(self, validated_data):
        dataset = Dataset(**validated_data)

        try:
            dataset.full_clean()
        except DjangoValidationError as error:
            if hasattr(error, "message_dict"):
                raise serializers.ValidationError(error.message_dict) from error

            raise serializers.ValidationError({"non_field_errors": error.messages}) from error

        dataset.save()
        return dataset


class DatasetDetailSerializer(DatasetListSerializer):
    storage = DatasetStorageSerializer(source="*", read_only=True)

    class Meta(DatasetListSerializer.Meta):
        fields = DatasetListSerializer.Meta.fields + [
            "description",
            "metadata",
            "metadata_types",
            "storage_uri",
            "species",
            "farm",
            "pool",
            "capture_date",
            "type_metadata",
            "storage",
        ]


class DatasetUpdateSerializer(DatasetCreateSerializer):
    def update(self, instance, validated_data):
        reference_unchanged = "storage_uri" not in validated_data and "s3_uri" not in validated_data

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        try:
            instance.full_clean(exclude={"storage_uri", "s3_uri"} if reference_unchanged else None)
        except DjangoValidationError as error:
            if hasattr(error, "message_dict"):
                raise serializers.ValidationError(error.message_dict) from error

            raise serializers.ValidationError({"non_field_errors": error.messages}) from error

        instance.save()
        return instance


class DatasetVersionCreateSerializer(serializers.Serializer):
    version_number = serializers.IntegerField(
        required=False,
        min_value=1,
        max_value=2_147_483_647,
    )
    version_label = JsonTextField(
        required=False,
        max_length=100,
        trim_whitespace=True,
        validators=[validate_version_label],
    )
    storage_uri = JsonTextField(
        max_length=2048, trim_whitespace=False, validators=[validate_storage_uri]
    )
    checksum = JsonTextField(
        required=False,
        allow_null=True,
        trim_whitespace=False,
        validators=[validate_checksum],
    )
    metadata = serializers.JSONField(default=dict, validators=[validate_metadata_object])

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError({"non_field_errors": ["Se requiere un objeto JSON."]})

        unknown_fields = sorted(data.keys() - self.fields.keys())
        errors = {field: ["Campo no admitido."] for field in unknown_fields}
        if "version_number" in data and type(data["version_number"]) not in (int, float):
            errors["version_number"] = ["Se requiere un entero JSON."]
        if errors:
            raise serializers.ValidationError(errors)
        return super().to_internal_value(data)

    def validate(self, attrs):
        if "version_number" not in attrs and "version_label" not in attrs:
            raise serializers.ValidationError(
                {"non_field_errors": ["Indica version_number o version_label."]}
            )
        try:
            validate_storage_uri(
                attrs["storage_uri"],
                attrs.get("version_number"),
            )
        except DjangoValidationError as error:
            raise serializers.ValidationError({"storage_uri": error.messages}) from error
        return attrs


class DatasetVersionSerializer(serializers.ModelSerializer):
    dataset_id = serializers.IntegerField(read_only=True)
    created_by_id = serializers.IntegerField(read_only=True)
    created_at = serializers.SerializerMethodField()
    has_links = serializers.BooleanField(read_only=True, default=False)

    class Meta:
        model = DatasetVersion
        fields = [
            "id",
            "dataset_id",
            "version_number",
            "version_label",
            "storage_uri",
            "checksum",
            "metadata",
            "created_by_id",
            "created_at",
            "has_links",
        ]

    @extend_schema_field(OpenApiTypes.DATETIME)
    def get_created_at(self, version):
        created_at = version.created_at.astimezone(UTC)
        return created_at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
