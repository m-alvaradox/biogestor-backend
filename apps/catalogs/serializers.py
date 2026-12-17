from rest_framework import serializers

from apps.ml_models.catalog_defaults import LEGACY_MODEL_TYPE_IDS
from apps.users.serializers import UserSummarySerializer

from .defaults import DATASET_LABEL_CODES
from .models import NAME_PATTERN, CatalogEntry, OrganizationSettings


class CatalogEntrySerializer(serializers.ModelSerializer):
    parent_id = serializers.UUIDField(read_only=True)
    legacy_code = serializers.SerializerMethodField()
    is_active = serializers.SerializerMethodField()

    class Meta:
        model = CatalogEntry
        fields = (
            "id",
            "category",
            "name",
            "parent_id",
            "is_active",
            "sort_order",
            "legacy_code",
        )

    def get_legacy_code(self, entry) -> str | None:
        return DATASET_LABEL_CODES.get(entry.pk)

    def get_is_active(self, entry) -> bool:
        return (
            entry.is_active
            and entry.pk not in LEGACY_MODEL_TYPE_IDS
            and entry.parent_id not in LEGACY_MODEL_TYPE_IDS
        )


class QuickCatalogEntrySerializer(serializers.Serializer):
    name = serializers.RegexField(NAME_PATTERN, max_length=100)
    parent_id = serializers.UUIDField(required=False, allow_null=True)

    def validate(self, attrs):
        category = self.context["category"]
        parent_id = attrs.get("parent_id")
        if category == CatalogEntry.Category.MODEL_SUBTYPE:
            if (
                parent_id in LEGACY_MODEL_TYPE_IDS
                or not CatalogEntry.objects.filter(
                    pk=parent_id, category=CatalogEntry.Category.MODEL_TYPE, is_active=True
                ).exists()
            ):
                raise serializers.ValidationError({"parent_id": ["Selecciona un tipo activo."]})
        elif parent_id is not None:
            raise serializers.ValidationError({"parent_id": ["Esta categoría no admite un padre."]})
        return attrs


class CatalogEntryUpdateSerializer(serializers.Serializer):
    """Partial update of a label by the administrator. The category never changes."""

    name = serializers.RegexField(NAME_PATTERN, max_length=100, required=False)
    sort_order = serializers.IntegerField(required=False, min_value=-(2**31), max_value=2**31 - 1)
    is_active = serializers.BooleanField(required=False)
    parent_id = serializers.UUIDField(required=False, allow_null=True)

    def validate(self, attrs):
        entry = self.instance
        if not attrs:
            raise serializers.ValidationError("Indica al menos un campo para actualizar.")
        if "parent_id" in attrs and attrs["parent_id"] != entry.parent_id:
            parent_id = attrs["parent_id"]
            if entry.category != CatalogEntry.Category.MODEL_SUBTYPE:
                raise serializers.ValidationError(
                    {"parent_id": ["Esta categoría no admite un padre."]}
                )
            if (
                parent_id in LEGACY_MODEL_TYPE_IDS
                or not CatalogEntry.objects.filter(
                    pk=parent_id, category=CatalogEntry.Category.MODEL_TYPE, is_active=True
                ).exists()
            ):
                raise serializers.ValidationError({"parent_id": ["Selecciona un tipo activo."]})
        return attrs


class OrganizationSettingsSerializer(serializers.ModelSerializer):
    name = serializers.RegexField(NAME_PATTERN, max_length=150)
    updated_by = UserSummarySerializer(read_only=True)

    class Meta:
        model = OrganizationSettings
        fields = ("name", "updated_by", "updated_at")
        read_only_fields = ("updated_at",)
