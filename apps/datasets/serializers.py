from datetime import UTC

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import serializers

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

    class Meta:
        model = Dataset
        fields = ["id", "name", "type", "status", "owner", "created_at"]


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

    class Meta:
        model = Dataset
        fields = [
            "id",
            "name",
            "type",
            "status",
            "owner",
            "created_at",
            "description",
            "metadata",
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
                raise serializers.ValidationError(
                    {"storage": {"s3_uri": ["Ya existe un dataset con esta referencia de S3."]}}
                )

        return attrs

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
            instance.full_clean(
                exclude={"storage_uri", "s3_uri"} if reference_unchanged else None
            )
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
    version_label = serializers.CharField(
        required=False,
        max_length=100,
        trim_whitespace=True,
        validators=[validate_version_label],
    )
    storage_uri = serializers.CharField(max_length=2048, trim_whitespace=False)
    checksum = serializers.CharField(trim_whitespace=False, validators=[validate_checksum])
    metadata = serializers.JSONField(default=dict, validators=[validate_metadata_object])

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError({"non_field_errors": ["Se requiere un objeto JSON."]})

        unknown_fields = sorted(data.keys() - self.fields.keys())
        errors = {field: ["Campo no admitido."] for field in unknown_fields}
        for field in ("storage_uri", "checksum", "version_label"):
            if field in data and not isinstance(data[field], str):
                errors[field] = ["Se requiere una cadena de texto."]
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
        if "version_number" in attrs and "version_label" not in attrs:
            attrs["version_label"] = f"v{attrs['version_number']}"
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
        ]

    def get_created_at(self, version):
        created_at = version.created_at.astimezone(UTC)
        return created_at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
