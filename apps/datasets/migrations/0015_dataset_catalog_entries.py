import django.db.models.deletion
from django.db import migrations, models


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
    ]
