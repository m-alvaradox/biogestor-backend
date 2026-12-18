"""Check experiment references and metric values on PostgreSQL writes."""

from django.db import migrations

REQUIRE_DATASET = "experiment_requires_dataset"
VALIDATE_MODEL_VERSION = "experiment_validate_model_version"
VALIDATE_METRIC_VALUE = "experiment_validate_metric_value"
PROTECT_METRIC_DEFINITION = "experiment_protect_metric_definition"
PROTECT_VERSION_MODEL = "experiment_protect_version_model"


def registry_names(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT quote_ident(current_schema())")
        schema = cursor.fetchone()[0]

    def qualified(name):
        return f"{schema}.{schema_editor.quote_name(name)}"

    tables = {
        "experiment": qualified(apps.get_model("experiments", "Experiment")._meta.db_table),
        "dataset": qualified(apps.get_model("experiments", "ExperimentDataset")._meta.db_table),
        "metric_value": qualified(apps.get_model("experiments", "MetricValue")._meta.db_table),
        "definition": qualified(apps.get_model("ml_models", "MetricDefinition")._meta.db_table),
        "version": qualified(apps.get_model("ml_models", "ModelVersion")._meta.db_table),
    }
    return tables, qualified


def add_integrity_triggers(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    tables, qualified = registry_names(apps, schema_editor)
    experiment = tables["experiment"]
    dataset = tables["dataset"]
    metric_value = tables["metric_value"]
    definition = tables["definition"]
    version = tables["version"]

    schema_editor.execute(f"""
        CREATE FUNCTION {qualified(REQUIRE_DATASET)}()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog
        AS $function$
        DECLARE
            checked_experiment_id uuid;
        BEGIN
            IF TG_ARGV[0] = 'experiment' THEN
                checked_experiment_id := NEW.id;
            ELSIF TG_OP = 'UPDATE' THEN
                IF NEW.experiment_id = OLD.experiment_id THEN
                    RETURN NULL;
                END IF;
                checked_experiment_id := OLD.experiment_id;
            ELSE
                checked_experiment_id := OLD.experiment_id;
            END IF;

            -- Concurrent removals must check the remaining usages one at a time.
            -- Take the row lock before querying again under READ COMMITTED.
            PERFORM 1 FROM {experiment}
            WHERE id = checked_experiment_id
            FOR NO KEY UPDATE;
            IF FOUND AND NOT EXISTS (
                SELECT 1 FROM {dataset} WHERE experiment_id = checked_experiment_id
            ) THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    CONSTRAINT = '{REQUIRE_DATASET}',
                    MESSAGE = 'El experimento requiere al menos una versión de dataset';
            END IF;
            RETURN NULL;
        END;
        $function$;
    """)
    schema_editor.execute(f"""
        CREATE CONSTRAINT TRIGGER {REQUIRE_DATASET}
        AFTER INSERT OR UPDATE OF id ON {experiment}
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION {qualified(REQUIRE_DATASET)}('experiment');
    """)
    schema_editor.execute(f"""
        CREATE CONSTRAINT TRIGGER {REQUIRE_DATASET}
        AFTER DELETE OR UPDATE OF experiment_id ON {dataset}
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION {qualified(REQUIRE_DATASET)}();
    """)

    schema_editor.execute(f"""
        CREATE FUNCTION {qualified(VALIDATE_MODEL_VERSION)}()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog
        AS $function$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF OLD.model_version_id = NEW.model_version_id THEN
                    RETURN NEW;
                END IF;
                IF EXISTS (SELECT 1 FROM {metric_value} WHERE experiment_id = OLD.id) THEN
                    RAISE EXCEPTION USING
                        ERRCODE = '23514',
                        CONSTRAINT = 'experiment_version_has_metrics',
                        MESSAGE = 'La versión del modelo tiene resultados experimentales';
                END IF;
            END IF;

            -- The normal foreign-key lock would allow changes to the version's model.
            PERFORM 1 FROM {version}
            WHERE id = NEW.model_version_id
            FOR SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23503',
                    MESSAGE = 'La versión evaluada del modelo no existe';
            END IF;
            RETURN NEW;
        END;
        $function$;
    """)
    schema_editor.execute(f"""
        CREATE TRIGGER {VALIDATE_MODEL_VERSION}
        BEFORE INSERT OR UPDATE OF model_version_id ON {experiment}
        FOR EACH ROW
        EXECUTE FUNCTION {qualified(VALIDATE_MODEL_VERSION)}();
    """)

    schema_editor.execute(f"""
        CREATE FUNCTION {qualified(VALIDATE_METRIC_VALUE)}()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog
        AS $function$
        DECLARE
            evaluated_model_id uuid;
            definition_model_id uuid;
            definition_type text;
            value_type text;
            valid_value boolean;
        BEGIN
            SELECT version.model_id INTO evaluated_model_id
            FROM {experiment} AS experiment
            JOIN {version} AS version ON version.id = experiment.model_version_id
            WHERE experiment.id = NEW.experiment_id
            FOR SHARE OF experiment, version;
            IF NOT FOUND THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23503',
                    MESSAGE = 'El experimento de la métrica no existe';
            END IF;

            SELECT model_id, data_type INTO definition_model_id, definition_type
            FROM {definition}
            WHERE id = NEW.metric_definition_id
            FOR SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23503',
                    MESSAGE = 'La definición de la métrica no existe';
            END IF;

            IF evaluated_model_id IS DISTINCT FROM definition_model_id THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    CONSTRAINT = 'experiment_metric_matches_model',
                    MESSAGE = 'La definición de la métrica no pertenece al modelo evaluado';
            END IF;

            value_type := jsonb_typeof(NEW.value);
            valid_value := CASE definition_type
                WHEN 'integer' THEN
                    CASE WHEN value_type = 'number'
                        THEN mod((NEW.value #>> '{{}}')::numeric, 1) = 0
                        ELSE false
                    END
                WHEN 'decimal' THEN value_type = 'number'
                WHEN 'string' THEN value_type = 'string'
                WHEN 'boolean' THEN value_type = 'boolean'
                ELSE false
            END;
            IF valid_value IS NOT TRUE THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    CONSTRAINT = 'experiment_metric_value_type',
                    MESSAGE = 'El valor no coincide con el tipo de la métrica';
            END IF;
            RETURN NEW;
        END;
        $function$;
    """)
    schema_editor.execute(f"""
        CREATE TRIGGER {VALIDATE_METRIC_VALUE}
        BEFORE INSERT OR UPDATE OF experiment_id, metric_definition_id, value ON {metric_value}
        FOR EACH ROW
        EXECUTE FUNCTION {qualified(VALIDATE_METRIC_VALUE)}();
    """)

    schema_editor.execute(f"""
        CREATE FUNCTION {qualified(PROTECT_METRIC_DEFINITION)}()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog
        AS $function$
        BEGIN
            IF (OLD.model_id, OLD.key, OLD.data_type, OLD.unit_id)
                IS DISTINCT FROM (NEW.model_id, NEW.key, NEW.data_type, NEW.unit_id)
                AND EXISTS (
                    SELECT 1 FROM {metric_value} WHERE metric_definition_id = OLD.id
                )
            THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    CONSTRAINT = '{PROTECT_METRIC_DEFINITION}',
                    MESSAGE = 'La definición tiene resultados experimentales';
            END IF;
            RETURN NEW;
        END;
        $function$;
    """)
    schema_editor.execute(f"""
        CREATE TRIGGER {PROTECT_METRIC_DEFINITION}
        BEFORE UPDATE OF model_id, key, data_type, unit_id ON {definition}
        FOR EACH ROW
        EXECUTE FUNCTION {qualified(PROTECT_METRIC_DEFINITION)}();
    """)

    schema_editor.execute(f"""
        CREATE FUNCTION {qualified(PROTECT_VERSION_MODEL)}()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog
        AS $function$
        BEGIN
            IF OLD.model_id IS DISTINCT FROM NEW.model_id
                AND EXISTS (SELECT 1 FROM {experiment} WHERE model_version_id = OLD.id)
            THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    CONSTRAINT = '{PROTECT_VERSION_MODEL}',
                    MESSAGE = 'La versión del modelo está referenciada por experimentos';
            END IF;
            RETURN NEW;
        END;
        $function$;
    """)
    schema_editor.execute(f"""
        CREATE TRIGGER {PROTECT_VERSION_MODEL}
        BEFORE UPDATE OF model_id ON {version}
        FOR EACH ROW
        EXECUTE FUNCTION {qualified(PROTECT_VERSION_MODEL)}();
    """)


def remove_integrity_triggers(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    tables, qualified = registry_names(apps, schema_editor)
    triggers = (
        (REQUIRE_DATASET, ("experiment", "dataset")),
        (VALIDATE_MODEL_VERSION, ("experiment",)),
        (VALIDATE_METRIC_VALUE, ("metric_value",)),
        (PROTECT_METRIC_DEFINITION, ("definition",)),
        (PROTECT_VERSION_MODEL, ("version",)),
    )
    for name, table_names in triggers:
        for table in table_names:
            schema_editor.execute(f"DROP TRIGGER {name} ON {tables[table]};")
        schema_editor.execute(f"DROP FUNCTION {qualified(name)}();")


class Migration(migrations.Migration):
    dependencies = [("experiments", "0001_initial")]

    operations = [migrations.RunPython(add_integrity_triggers, remove_integrity_triggers)]
