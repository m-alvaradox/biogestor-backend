from importlib import import_module

from django.db import migrations


def protect_hierarchy(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return

    catalog = apps.get_model("catalogs", "CatalogEntry")
    table = schema_editor.quote_name(catalog._meta.db_table)
    check_name = "catalog_entry_hierarchy_check"
    function = schema_editor.quote_name(check_name)

    schema_editor.execute(f"LOCK TABLE {table} IN SHARE ROW EXCLUSIVE MODE")
    invalid_id = (
        catalog.objects.using(connection.alias)
        .filter(category="model_subtype")
        .exclude(parent__category="model_type")
        .order_by("pk")
        .values_list("pk", flat=True)
        .first()
    )
    if invalid_id is not None:
        raise RuntimeError(f"El subtipo {invalid_id} tiene un padre inválido.")

    schema_editor.execute(
        f"""
        CREATE OR REPLACE FUNCTION {function}()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $function$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF OLD.category = 'model_type'
                    AND NEW.category <> 'model_type'
                    AND EXISTS (SELECT 1 FROM {table} WHERE parent_id = OLD.id)
                THEN
                    RAISE EXCEPTION USING
                        ERRCODE = '23514',
                        CONSTRAINT = '{check_name}',
                        MESSAGE = 'No se puede cambiar la categoría de un tipo con subtipos.';
                END IF;
            END IF;

            IF NEW.category = 'model_subtype' THEN
                IF NEW.parent_id IS NULL OR NEW.parent_id = NEW.id OR NOT EXISTS (
                    SELECT 1 FROM {table}
                    WHERE id = NEW.parent_id AND category = 'model_type'
                    FOR SHARE
                ) THEN
                    RAISE EXCEPTION USING
                        ERRCODE = '23514',
                        CONSTRAINT = '{check_name}',
                        MESSAGE = 'El padre debe ser un tipo de modelo válido.';
                END IF;
            ELSIF NEW.parent_id IS NOT NULL THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    CONSTRAINT = '{check_name}',
                    MESSAGE = 'Solo los subtipos pueden tener padre.';
            END IF;

            RETURN NEW;
        END;
        $function$;
        """
    )


def restore_previous_hierarchy(apps, schema_editor):
    previous = import_module("apps.catalogs.migrations.0003_catalog_hierarchy_trigger")
    previous.remove_trigger(apps, schema_editor)
    previous.install_trigger(apps, schema_editor)


class Migration(migrations.Migration):
    dependencies = [
        ("catalogs", "0007_seed_organization_settings"),
    ]

    operations = [
        migrations.RunPython(protect_hierarchy, restore_previous_hierarchy),
    ]