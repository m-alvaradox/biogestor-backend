# ADP-12 — Migración y restauración de BioGestor

Ensaya primero en una instancia de PostgreSQL 17 aislada. Usa el mismo rol de base de
datos que empleará Django y verifica que tenga acceso a las tablas y pueda aplicar las
migraciones. Registra los commits de backend y frontend, la última migración aplicada
por aplicación y la fecha del respaldo.

## Respaldo y ensayo

1. Detén las escrituras del entorno que vas a migrar durante la ventana de mantenimiento.
   Registra el conteo y los IDs de datasets, versiones de dataset, modelos, versiones
   de modelo y vínculos. Incluye responsables, referencias, checksums, metadatos y los
   UUID de las dos versiones en cada vínculo. Guarda este inventario junto al respaldo.
2. Configura `PGHOST`, `PGPORT`, `PGUSER` y un mecanismo de autenticación de PostgreSQL.
   Define `SOURCE_DB` como la base que respaldarás y `RESTORE_DB` como una **base nueva
   y vacía** en el entorno de ensayo. Ejecuta los comandos de restauración con la
   conexión de ensayo.

   ```bash
   pg_dump --format=custom --file=biogestor-pre-adp.dump "$SOURCE_DB"
   sha256sum biogestor-pre-adp.dump
   pg_restore --list biogestor-pre-adp.dump
   createdb "$RESTORE_DB"
   pg_restore --exit-on-error --no-owner --no-privileges \
     --dbname="$RESTORE_DB" biogestor-pre-adp.dump
   ```

   Reaplica los permisos del rol de aplicación según la configuración del entorno.
   Compara el inventario restaurado con el original antes de migrar.
3. Apunta Django a la base restaurada con las variables `POSTGRES_*`. Desde la
   rama que incorpora las adecuaciones, revisa `migrate --plan`, ejecuta
   `python manage.py migrate` y comprueba que `python manage.py migrate --check`
   termina correctamente.
4. Compara de nuevo los IDs, relaciones y valores históricos. Comprueba también
   que las etiquetas del catálogo correspondan a los códigos previos, que las
   etiquetas textuales se conserven, que el checksum histórico siga disponible y
   que la información de referencia y los metadatos migrados sean visibles.
5. Con el frontend de la misma rama, verifica el inicio de sesión, el catálogo
   y la edición de datasets y modelos, el historial de versiones, la consulta de
   vínculos y la protección frente a borrados. Confirma los resultados antes de
   reabrir las escrituras.

## Recuperación si falla la actualización

Mantén las escrituras suspendidas. Conserva la base que falló para el diagnóstico
y prepara otra base vacía. Verifica el hash, restaura el respaldo anterior y
compara el inventario. Vuelve a desplegar los commits anteriores del backend y
frontend, apunta el backend a la base restaurada y comprueba las rutas esenciales
antes de reabrir escrituras. La recuperación no requiere revertir manualmente
migraciones ni marcar migraciones como aplicadas.

## Prueba automatizada

La regresión `Adp12UpgradeTests` parte del esquema anterior a ADP-01 y comprueba
que el salto al esquema actual conserva IDs, metadatos, checksums, métricas
históricas y vínculos exactos por UUID. Puede ejecutarse en PostgreSQL con
`python manage.py test apps.datasets.tests.test_migrations.Adp12UpgradeTests`.
