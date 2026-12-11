from uuid import NAMESPACE_URL, uuid5

import django.db.models.deletion
from django.db import migrations, models


def backfill_labels(apps, schema_editor):
    database = schema_editor.connection.alias
    datasets = apps.get_model("datasets", "Dataset").objects.using(database)
    entries = apps.get_model("catalogs", "CatalogEntry").objects.using(database)
    for field, codes in (
        ("type", ("audio", "image", "video", "csv", "text", "other")),
        ("status", ("active", "processing", "archived", "error")),
    ):
        for code in codes:
            identifier = uuid5(NAMESPACE_URL, f"biogestor:dataset_{field}:{code}")
            pending = datasets.filter(**{field: code})
            if pending.exists():
                if not entries.filter(pk=identifier, category=f"dataset_{field}").exists():
                    raise RuntimeError(f"Falta la etiqueta histórica dataset_{field}:{code}.")
                pending.update(**{f"{field}_entry_id": identifier})


class Migration(migrations.Migration):
    dependencies = [
        ("catalogs", "0005_seed_dataset_labels"),
        ("datasets", "0014_optional_datasetversion_checksum"),
    ]
    operations = [
        migrations.AlterField(
            model_name="dataset",
            name="type",
            field=models.CharField(
                blank=True,
                null=True,
                max_length=20,
                choices=[
                    ("audio", "Audio"),
                    ("image", "Image"),
                    ("video", "Video"),
                    ("csv", "CSV"),
                    ("text", "Text"),
                    ("other", "Other"),
                ],
            ),
        ),
        migrations.AlterField(
            model_name="dataset",
            name="status",
            field=models.CharField(
                blank=True,
                null=True,
                max_length=20,
                default="active",
                choices=[
                    ("active", "Active"),
                    ("processing", "Processing"),
                    ("archived", "Archived"),
                    ("error", "Error"),
                ],
            ),
        ),
        migrations.AddField(
            model_name="dataset",
            name="type_entry",
            field=models.ForeignKey(
                blank=True,
                null=True,
                db_column="type_id",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="type_datasets",
                to="catalogs.catalogentry",
            ),
        ),
        migrations.AddField(
            model_name="dataset",
            name="status_entry",
            field=models.ForeignKey(
                blank=True,
                null=True,
                db_column="status_id",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="status_datasets",
                to="catalogs.catalogentry",
            ),
        ),
        migrations.AddConstraint(
            model_name="dataset",
            constraint=models.CheckConstraint(
                condition=models.Q(type__isnull=False) | models.Q(type_entry__isnull=False),
                name="dataset_type_or_catalog_required",
            ),
        ),
        migrations.RunPython(backfill_labels, migrations.RunPython.noop),
    ]
