from rest_framework import serializers

from .defaults import DATASET_LABEL_CODES
from .models import NAME_PATTERN, CatalogEntry


class CatalogEntrySerializer(serializers.ModelSerializer):
    parent_id = serializers.UUIDField(read_only=True)
    legacy_code = serializers.SerializerMethodField()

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

    def get_legacy_code(self, entry):
        return DATASET_LABEL_CODES.get(entry.pk)


class QuickCatalogEntrySerializer(serializers.Serializer):
    name = serializers.RegexField(NAME_PATTERN, max_length=100)
    parent_id = serializers.UUIDField(required=False, allow_null=True)

    def validate(self, attrs):
        category = self.context["category"]
        parent_id = attrs.get("parent_id")
        if category == CatalogEntry.Category.MODEL_SUBTYPE:
            if not CatalogEntry.objects.filter(
                pk=parent_id, category=CatalogEntry.Category.MODEL_TYPE, is_active=True
            ).exists():
                raise serializers.ValidationError({"parent_id": ["Selecciona un tipo activo."]})
        elif parent_id is not None:
            raise serializers.ValidationError({"parent_id": ["Esta categoría no admite un padre."]})
        return attrs
