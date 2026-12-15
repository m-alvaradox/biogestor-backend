# S4-05 · Roles y permisos configurables

[Issue #48](https://github.com/m-alvaradox/biogestor-backend/issues/48) · PB-09

`Role` tiene un código estable, nombre único, descripción, estado y fechas. Un perfil
referencia un rol mediante `User.role`. La clave foránea reutiliza la columna histórica
`role` y protege los roles asignados frente a la eliminación. Las respuestas de la API
siguen exponiendo el código del rol.

`Permission.code` identifica el permiso como `recurso.operación`. La base de datos
valida el formato y la unicidad del par. La relación muchos a muchos entre roles
y permisos impide concesiones duplicadas. `Role.allows(resource, operation)`
comprueba la concesión y el estado activo del rol.

## Matriz inicial

| Recurso | Operaciones sembradas | Concesiones iniciales de `administrator` |
| --- | --- | --- |
| `dashboard` | `view` | — |
| `datasets` | `view`, `create`, `update`, `delete` | Todas |
| `dataset_versions` | `view`, `create`, `update`, `delete` | Todas |
| `models` | `view`, `create`, `update`, `delete` | Todas |
| `model_versions` | `view`, `create`, `update`, `delete` | `view`, `create`, `delete` |
| `metric_definitions` | `view`, `create`, `update`, `delete` | — |
| `experiments` | `view`, `ingest` | — |
| `integrations` | `view` | — |
| `catalogs` | `create_inline` | `create_inline` |

Los 25 códigos siguen la [matriz de permisos de la especificación técnica](https://github.com/m-alvaradox/biogestor-docs/blob/03d087c887310902aef98c1a171b15721428e2aa/02%20-%20Especificaci%C3%B3n%20T%C3%A9cnica.md#20-matriz-de-permisos).
Las 16 concesiones iniciales reflejan las operaciones delegables que ya podía ejercer
el administrador, incluida la creación de etiquetas. Los accesos históricos a usuarios
y catálogos siguen disponibles a través de las reglas existentes.

## Migración y privilegios

`users.0003_configurable_roles` crea las tablas. `users.0004_profile_role` siembra la
matriz y crea los roles históricos antes de añadir la clave foránea. Conserva el ID del
perfil, su cuenta Django, las referencias de titularidad y los códigos históricos.
Los códigos distintos de `administrator` quedan inactivos y sin concesiones iniciales.
Revertir solo `0004` restaura el campo de texto y conserva los roles y permisos sembrados.

`administrator` preserva el acceso previo en BioGestor. El indicador de superusuario
`is_superuser` pertenece a la cuenta Django y se conserva con su valor original.
Las cuentas existentes con perfil activo siguen bajo la autorización previa de la API.
S4-06 aplicará la matriz persistida por petición. S4-09 implementará la administración
de cuentas reservada al superusuario.

## Verificación

```bash
docker compose run --rm backend python manage.py test apps.users
docker compose run --rm backend python manage.py makemigrations --check --dry-run
```

La prueba de migración parte de una base PostgreSQL con cuentas y perfiles sintéticos
creados en el esquema anterior.
