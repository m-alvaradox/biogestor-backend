import django.db.models.deletion
from django.db import migrations, models


def install_trigger(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    version = apps.get_model("ml_models", "ModelVersion")
    catalog = apps.get_model("catalogs", "CatalogEntry")
    table = schema_editor.quote_name(version._meta.db_table)
    entries = schema_editor.quote_name(catalog._meta.db_table)
    schema_editor.execute(
        f"""
        CREATE FUNCTION ml_model_version_status_category() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM {entries}
                WHERE id = NEW.status_id AND category = 'model_status'
            ) THEN
                RAISE EXCEPTION USING ERRCODE = '23514',
                    CONSTRAINT = 'ml_model_version_status_category',
                    MESSAGE = 'El estado debe pertenecer al catálogo model_status.';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER ml_model_version_status_category
        BEFORE INSERT OR UPDATE OF status_id ON {table}
        FOR EACH ROW EXECUTE FUNCTION ml_model_version_status_category();
        """
    )


def remove_trigger(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    version = apps.get_model("ml_models", "ModelVersion")
    table = schema_editor.quote_name(version._meta.db_table)
    schema_editor.execute(f"DROP TRIGGER ml_model_version_status_category ON {table};")
    schema_editor.execute("DROP FUNCTION ml_model_version_status_category();")


class Migration(migrations.Migration):
    dependencies = [("ml_models", "0012_populate_modelversion_status")]
    operations = [
        migrations.RemoveIndex(model_name="modelversion", name="ml_version_status_list_idx"),
        migrations.RemoveConstraint(
            model_name="modelversion", name="ml_model_version_status_valid"
        ),
        migrations.AlterField(
            model_name="modelversion",
            name="status",
            field=models.CharField(
                choices=[
                    ("experimental", "Experimental"),
                    ("evaluation", "Evaluation"),
                    ("approved", "Approved"),
                    ("obsolete", "Obsolete"),
                ],
                default="experimental",
                max_length=20,
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name="modelversion",
            name="status_entry",
            field=models.ForeignKey(
                db_column="status_id",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="model_versions",
                to="catalogs.catalogentry",
            ),
        ),
        migrations.AddConstraint(
            model_name="modelversion",
            constraint=models.CheckConstraint(
                condition=models.Q(status__isnull=True)
                | models.Q(status__in=["experimental", "evaluation", "approved", "obsolete"]),
                name="ml_model_version_status_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="modelversion",
            index=models.Index(
                fields=["model", "status_entry", "-created_at", "-id"],
                name="ml_version_status_list_idx",
            ),
        ),
        migrations.RunPython(install_trigger, remove_trigger),
    ]
