from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ml_models", "0009_model_catalog_constraints"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="model",
            name="ml_model_type_valid",
        ),
        migrations.AlterField(
            model_name="model",
            name="type",
            field=models.CharField(
                blank=True,
                choices=[
                    ("classification", "Classification"),
                    ("regression", "Regression"),
                    ("detection", "Detection"),
                    ("segmentation", "Segmentation"),
                    ("tracking", "Tracking"),
                ],
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddConstraint(
            model_name="model",
            constraint=models.CheckConstraint(
                condition=models.Q(("type__isnull", True))
                | models.Q(
                    (
                        "type__in",
                        [
                            "classification",
                            "regression",
                            "detection",
                            "segmentation",
                            "tracking",
                        ],
                    )
                ),
                name="ml_model_type_valid",
            ),
        ),
    ]
