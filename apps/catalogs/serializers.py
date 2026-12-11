from rest_framework import serializers

from apps.ml_models.catalog_defaults import LEGACY_MODEL_TYPE_IDS

from .defaults import DATASET_LABEL_CODES
from .models import NAME_PATTERN, CatalogEntry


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
