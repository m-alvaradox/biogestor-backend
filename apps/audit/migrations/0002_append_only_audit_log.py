from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]

    operations = [
        migrations.RunSQL(
            sql="""
                CREATE FUNCTION audit_log_reject_mutation()
                RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    RAISE EXCEPTION USING ERRCODE = '23514',
                        MESSAGE = 'La auditoría solo admite inserciones.';
                END;
                $$;

                CREATE TRIGGER audit_log_append_only
                BEFORE UPDATE OR DELETE ON audit_auditlog
                FOR EACH STATEMENT
                EXECUTE FUNCTION audit_log_reject_mutation();
            """,
            reverse_sql="""
                DROP TRIGGER audit_log_append_only ON audit_auditlog;
                DROP FUNCTION audit_log_reject_mutation();
            """,
        ),
    ]
