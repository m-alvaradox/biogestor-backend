from django.db import migrations, models
import django.db.models.deletion


TRIGGER_NAME = "ml_model_catalog_assignment_check"
FUNCTION_NAME = "ml_model_catalog_assignment_check"


def install_trigger(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    model = apps.get_model("ml_models", "Model")
    catalog = apps.get_model("catalogs", "CatalogEntry")
    model_table = schema_editor.quote_name(model._meta.db_table)
    catalog_table = schema_editor.quote_name(catalog._meta.db_table)
    trigger = schema_editor.quote_name(TRIGGER_NAME)
    function = schema_editor.quote_name(FUNCTION_NAME)
    schema_editor.execute(
        f"""
        CREATE OR REPLACE FUNCTION {function}()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $function$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM {catalog_table}
                WHERE id = NEW.type_id AND category = 'model_type'
            ) THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    CONSTRAINT = '{TRIGGER_NAME}',
                    MESSAGE = 'El tipo debe pertenecer al catálogo model_type.';
            END IF;
            IF NEW.subtype_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM {catalog_table}
                WHERE id = NEW.subtype_id
                    AND category = 'model_subtype'
                    AND parent_id = NEW.type_id
            ) THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    CONSTRAINT = '{TRIGGER_NAME}',
                    MESSAGE = 'El subtipo debe pertenecer al tipo seleccionado.';
            END IF;
            RETURN NEW;
        END;
        $function$;
        """
    )
    schema_editor.execute(
        f"""
        DROP TRIGGER IF EXISTS {trigger} ON {model_table};
        CREATE TRIGGER {trigger}
        BEFORE INSERT OR UPDATE ON {model_table}
        FOR EACH ROW
        EXECUTE FUNCTION {function}();
        """
    )


def remove_trigger(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    model = apps.get_model("ml_models", "Model")
    model_table = schema_editor.quote_name(model._meta.db_table)
    trigger = schema_editor.quote_name(TRIGGER_NAME)
    function = schema_editor.quote_name(FUNCTION_NAME)
    schema_editor.execute(f"DROP TRIGGER {trigger} ON {model_table};")
    schema_editor.execute(f"DROP FUNCTION {function}();")


class Migration(migrations.Migration):
    dependencies = [
        ("ml_models", "0008_populate_model_type"),
    ]

    operations = [
        migrations.AlterField(
            model_name="model",
            name="type_entry",
            field=models.ForeignKey(
                db_column="type_id",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="type_models",
                to="catalogs.catalogentry",
            ),
        ),
        migrations.RunPython(install_trigger, remove_trigger),
    ]
