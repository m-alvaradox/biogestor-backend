from django.db import migrations


TRIGGER_NAME = "catalog_entry_hierarchy_check"
FUNCTION_NAME = "catalog_entry_hierarchy_check"


def install_trigger(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    table = schema_editor.quote_name(apps.get_model("catalogs", "CatalogEntry")._meta.db_table)
    trigger = schema_editor.quote_name(TRIGGER_NAME)
    function = schema_editor.quote_name(FUNCTION_NAME)
    schema_editor.execute(
        f"""
        CREATE FUNCTION {function}()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $function$
        BEGIN
            IF NEW.category = 'model_subtype' THEN
                IF NEW.parent_id IS NULL THEN
                    RAISE EXCEPTION USING
                        ERRCODE = '23514',
                        CONSTRAINT = '{TRIGGER_NAME}',
                        MESSAGE = 'Cada subtipo debe tener un tipo de modelo.';
                END IF;
                IF NOT EXISTS (
                    SELECT 1
                    FROM {table}
                    WHERE id = NEW.parent_id AND category = 'model_type'
                ) THEN
                    RAISE EXCEPTION USING
                        ERRCODE = '23514',
                        CONSTRAINT = '{TRIGGER_NAME}',
                        MESSAGE = 'El padre debe ser un tipo de modelo.';
                END IF;
            ELSIF NEW.parent_id IS NOT NULL THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    CONSTRAINT = '{TRIGGER_NAME}',
                    MESSAGE = 'Solo los subtipos pueden tener padre.';
            END IF;
            RETURN NEW;
        END;
        $function$;
        """
    )
    schema_editor.execute(
        f"""
        CREATE TRIGGER {trigger}
        BEFORE INSERT OR UPDATE ON {table}
        FOR EACH ROW
        EXECUTE FUNCTION {function}();
        """
    )


def remove_trigger(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    table = schema_editor.quote_name(apps.get_model("catalogs", "CatalogEntry")._meta.db_table)
    trigger = schema_editor.quote_name(TRIGGER_NAME)
    function = schema_editor.quote_name(FUNCTION_NAME)
    schema_editor.execute(f"DROP TRIGGER {trigger} ON {table};")
    schema_editor.execute(f"DROP FUNCTION {function}();")


class Migration(migrations.Migration):
    dependencies = [
        ("catalogs", "0002_seed_model_types"),
    ]

    operations = [
        migrations.RunPython(install_trigger, remove_trigger),
    ]
