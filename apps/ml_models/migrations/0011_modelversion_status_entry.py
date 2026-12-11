import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("catalogs", "0004_seed_model_statuses"),
        ("ml_models", "0010_nullable_legacy_model_type"),
    ]

    operations = [
        migrations.AddField(
            model_name="modelversion",
            name="status_entry",
            field=models.ForeignKey(
                db_column="status_id",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="model_versions",
                to="catalogs.catalogentry",
            ),
        ),
    ]
