from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("catalogs", "0003_catalog_hierarchy_trigger"),
        ("ml_models", "0006_optional_modelversion_checksum"),
    ]

    operations = [
        migrations.AddField(
            model_name="model",
            name="type_entry",
            field=models.ForeignKey(
                db_column="type_id",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="type_models",
                to="catalogs.catalogentry",
            ),
        ),
        migrations.AddField(
            model_name="model",
            name="subtype_entry",
            field=models.ForeignKey(
                blank=True,
                db_column="subtype_id",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="subtype_models",
                to="catalogs.catalogentry",
            ),
        ),
    ]
