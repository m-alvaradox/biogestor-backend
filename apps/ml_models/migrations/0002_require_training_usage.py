"""Require a training dataset when a new model version is committed."""

from django.db import migrations


TRIGGER_NAME = "ml_model_version_requires_training"


def registry_names(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT quote_ident(current_schema())")
        schema = cursor.fetchone()[0]

    version = apps.get_model("ml_models", "ModelVersion")
    usage = apps.get_model("ml_models", "ModelVersionDatasetVersion")
    version_table = f"{schema}.{schema_editor.quote_name(version._meta.db_table)}"
    usage_table = f"{schema}.{schema_editor.quote_name(usage._meta.db_table)}"
    function = f"{schema}.{schema_editor.quote_name(TRIGGER_NAME)}"
    return version_table, usage_table, function


def require_training_usage(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    version_table, usage_table, function = registry_names(apps, schema_editor)
    schema_editor.execute(f"""
        CREATE FUNCTION {function}()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog
        AS $function$
        BEGIN
            IF EXISTS (SELECT 1 FROM {version_table} WHERE id = NEW.id)
                AND NOT EXISTS (
                    SELECT 1 FROM {usage_table}
                    WHERE model_version_id = NEW.id AND usage_type = 'training'
                )
            THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    CONSTRAINT = '{TRIGGER_NAME}',
                    MESSAGE = 'La versión requiere al menos un dataset de entrenamiento';
            END IF;
            RETURN NULL;
        END;
        $function$;
    """)
    schema_editor.execute(f"""
        CREATE CONSTRAINT TRIGGER {TRIGGER_NAME}
        AFTER INSERT ON {version_table}
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION {function}();
    """)


def remove_training_requirement(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    version_table, _, function = registry_names(apps, schema_editor)
    schema_editor.execute(f"DROP TRIGGER {TRIGGER_NAME} ON {version_table};")
    schema_editor.execute(f"DROP FUNCTION {function}();")


class Migration(migrations.Migration):
    dependencies = [("ml_models", "0001_registry")]

    operations = [migrations.RunPython(require_training_usage, remove_training_requirement)]
