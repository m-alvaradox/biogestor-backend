from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("ml_models", "0013_finalize_modelversion_status")]

    operations = [
        migrations.AddField(
            model_name="model",
            name="legacy_catalog_assignment",
            field=models.JSONField(blank=True, default=dict, editable=False),
        ),
    ]
