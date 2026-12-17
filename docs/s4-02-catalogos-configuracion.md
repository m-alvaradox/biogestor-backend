# S4-02 · API de catálogos y configuración

[Issue #46](https://github.com/m-alvaradox/biogestor-backend/issues/46) · PB-23

## Endpoints

| Método | Ruta | Acceso |
| --- | --- | --- |
| GET | `/api/v1/catalogs/{category}/` | `catalogs.view` |
| POST | `/api/v1/catalogs/{category}/` | `catalogs.create_inline` (creación rápida) |
| GET | `/api/v1/catalogs/{category}/{id}/` | `catalogs.view` |
| PATCH, DELETE | `/api/v1/catalogs/{category}/{id}/` | Administrador |
| GET, PATCH | `/api/v1/settings/organization/` | Administrador |

El administrador es una cuenta Django con `is_superuser` y un perfil activo. Las rutas
exclusivas devuelven 401 sin autenticación válida o con perfil inactivo y 403 para
cualquier otro perfil. S4-06 sustituye la matriz en código por los permisos guardados.

`{category}` admite las siete categorías de S4-01, incluidas `metric_unit` y `department`.

## Reglas de las etiquetas

- `PATCH` acepta `name`, `sort_order`, `is_active` y `parent_id`. La categoría no cambia.
- Un nombre repetido en la misma categoría y padre devuelve 409.
- Solo los subtipos personalizados sin referencias pueden cambiar de padre. El nuevo padre
  debe ser un tipo de modelo activo. Un subtipo inicial con UUID estable o un subtipo en
  uso conserva su tipo (409).
- `DELETE` devuelve 409 si la etiqueta está referenciada por datasets, modelos, versiones
  o subtipos. La alternativa es desactivarla: deja de aparecer en los selectores y los
  registros históricos conservan la referencia.
- Las etiquetas iniciales con UUID estable (tipos y estados de datasets, tipos y subtipos
  de modelos, estados de versiones) no se eliminan, porque la API resuelve con ellas los
  códigos heredados. Se pueden renombrar o desactivar.
- `Activo` (estado de dataset) y `Experimental` (estado de versión) son los valores por
  defecto de los registros nuevos y no se desactivan.

## Organización

`PATCH` acepta `name` (1–150 caracteres, sin espacios en los extremos) y guarda el perfil
que hizo el cambio en `updated_by`. Si la fila no existe, `GET` la recrea con `BioDynamics`.

## Verificación

```bash
docker compose run --rm backend python manage.py test apps.catalogs
docker compose run --rm backend python manage.py spectacular --validate --fail-on-warn > /dev/null
```
