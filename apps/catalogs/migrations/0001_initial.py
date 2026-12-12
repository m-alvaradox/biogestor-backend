from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="CatalogEntry",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("category", models.CharField(choices=[("dataset_type", "Dataset type"), ("dataset_status", "Dataset status"), ("model_type", "Model type"), ("model_subtype", "Model subtype"), ("model_status", "Model status"), ("metric_unit", "Metric unit"), ("department", "Department")], max_length=50)),
                ("name", models.CharField(max_length=100)),
                ("is_active", models.BooleanField(default=True)),
                ("sort_order", models.IntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "parent",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="children",
                        to="catalogs.catalogentry",
                    ),
                ),
            ],
            options={
                "ordering": ["sort_order", "name", "id"],
                "indexes": [
                    models.Index(
                        fields=["category", "is_active", "sort_order", "name"],
                        name="catalog_entry_query_idx",
                    )
                ],
            },
        ),
        migrations.AddConstraint(
            model_name="catalogentry",
            constraint=models.CheckConstraint(
                condition=models.Q(("category__in", ["dataset_type", "dataset_status", "model_type", "model_subtype", "model_status", "metric_unit", "department"])),
                name="catalog_entry_category_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="catalogentry",
            constraint=models.CheckConstraint(
                condition=models.Q(("name__regex", r"(?s)\A\S(?:.*\S)?\Z")),
                name="catalog_entry_name_format",
            ),
        ),
        migrations.AddConstraint(
            model_name="catalogentry",
            constraint=models.CheckConstraint(
                condition=(models.Q(("category", "model_subtype"), ("parent__isnull", False)) | ~models.Q(("category", "model_subtype"), _connector="AND") & models.Q(("parent__isnull", True))),
                name="catalog_entry_parent_category",
            ),
        ),
        migrations.AddConstraint(
            model_name="catalogentry",
            constraint=models.UniqueConstraint(
                fields=("category", "parent", "name"),
                name="catalog_entry_unique_name",
                nulls_distinct=False,
            ),
        ),
    ]
