from rest_framework import serializers

from .models import CatalogEntry


class CatalogEntrySerializer(serializers.ModelSerializer):
    parent_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = CatalogEntry
        fields = (
            "id",
            "category",
            "name",
            "parent_id",
            "is_active",
            "sort_order",
        )
