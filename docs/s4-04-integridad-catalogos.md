# S4-04 · Datos iniciales e integridad del catálogo

[Issue #47](https://github.com/m-alvaradox/biogestor-backend/issues/47) · PB-23

La migración `catalogs.0009_seed_units_and_departments` agrega una etiqueta inicial por categoría pendiente, `km` para `metric_unit` e `Investigación` para `department`. Las dos son administrables desde Configuración.

La carga conserva las etiquetas raíz homónimas, incluido su UUID, estado y orden. Las nuevas usan UUID v5 derivados de `biogestor:metric_unit:km` y `biogestor:department:research`. Una etiqueta renombrada conserva su UUID. Al revertir la migración se conservan las filas porque pueden tener referencias o cambios administrativos.

## Matriz de integridad

| Caso | Resultado esperado | Evidencia automatizada |
| --- | --- | --- |
| Instalación limpia | La unidad y el departamento existen activos con sus UUID deterministas. | [Pruebas de la carga inicial](../apps/catalogs/test_initial_labels.py) |
| Dos ejecuciones de la carga | Cada ejecución produce el mismo inventario, incluidos UUID, categoría, nombre, padre, actividad y orden. | [Prueba de migración y repetición](../apps/catalogs/test_initial_labels.py) |
| Migración con un perfil histórico | El departamento inactivo de prueba conserva el UUID `b743ea17-b6d4-4660-ac91-66119e24903e`, el orden 42 y la FK del perfil antes y después de migrar y repetir la carga. | [Prueba de migración y repetición](../apps/catalogs/test_initial_labels.py) |
| Alta duplicada | Un segundo POST con el mismo departamento recibe HTTP 409 y queda una sola fila. | [Pruebas de administración del catálogo](../apps/catalogs/test_api.py) |
| Jerarquía inválida | PostgreSQL rechaza relaciones padre–subtipo incompatibles. | [Pruebas de restricciones del catálogo](../apps/catalogs/tests.py) |
| Etiqueta histórica inactiva | El listado habitual la excluye y la consulta con `include_inactive=true` la incluye. | [Pruebas de filtros del catálogo](../apps/catalogs/tests.py) |
| Etiqueta referenciada | DELETE devuelve HTTP 409. La desactivación está permitida y la FK histórica conserva su UUID. | [Pruebas de administración del catálogo](../apps/catalogs/test_api.py) |

## Reproducción en PostgreSQL

La verificación local en PostgreSQL desde una base de prueba nueva completó las **359 pruebas** de la suite. La comprobación `makemigrations --check --dry-run` no detectó cambios pendientes.

```bash
python manage.py makemigrations --check --dry-run
python manage.py test apps.catalogs apps.datasets.tests.test_seed_data apps.ml_models.test_metric_definitions apps.users.test_account_profile_migrations --noinput
```

Las pruebas crean una base de prueba. La prueba histórica usa `MigrationExecutor` para preparar el esquema anterior, aplicar la migración y ejecutar directamente la rutina de carga dos veces sobre las mismas filas.
