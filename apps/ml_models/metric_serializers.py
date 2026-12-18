from rest_framework import serializers

from apps.catalogs.models import CatalogEntry

from .models import SHORT_TEXT_PATTERN, MetricDefinition


class MetricDefinitionSerializer(serializers.ModelSerializer):
    model_id = serializers.UUIDField(read_only=True)
    unit_id = serializers.UUIDField(read_only=True, allow_null=True)
    unit_name = serializers.CharField(source="unit.name", read_only=True, allow_null=True)

    class Meta:
        model = MetricDefinition
        fields = (
            "id",
            "model_id",
            "name",
            "key",
            "data_type",
            "unit_id",
            "unit_name",
            "is_required",
            "optimization_direction",
            "is_active",
            "created_at",
            "updated_at",
        )


class MetricDefinitionWriteSerializer(serializers.Serializer):
    name = serializers.RegexField(SHORT_TEXT_PATTERN, max_length=150, trim_whitespace=False)
    key = serializers.RegexField(
        r"\A[A-Za-z0-9_][A-Za-z0-9_.-]*\Z", max_length=100, trim_whitespace=False
    )
    data_type = serializers.ChoiceField(choices=MetricDefinition.DataType.choices)
    unit_id = serializers.UUIDField(required=False, allow_null=True)
    is_required = serializers.BooleanField(required=False)
    optimization_direction = serializers.ChoiceField(
        choices=MetricDefinition.OptimizationDirection.choices, required=False, allow_null=True
    )
    is_active = serializers.BooleanField(required=False)

    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = data.keys() - self.fields.keys()
            if unknown:
                raise serializers.ValidationError(
                    {field: "Campo no admitido." for field in sorted(unknown)}
                )
        return super().to_internal_value(data)

    def validate_unit_id(self, unit_id):
        if unit_id is None or (self.instance is not None and unit_id == self.instance.unit_id):
            return unit_id
        if (
            not CatalogEntry.objects.select_for_update()
            .filter(pk=unit_id, category=CatalogEntry.Category.METRIC_UNIT, is_active=True)
            .exists()
        ):
            raise serializers.ValidationError(
                "Selecciona una unidad activa del catálogo de métricas."
            )
        return unit_id

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Indica al menos un campo para actualizar.")
        return attrs
