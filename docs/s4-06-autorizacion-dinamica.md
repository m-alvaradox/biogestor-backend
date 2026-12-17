# S4-06 · Autorización dinámica DRF

[Issue #49](https://github.com/m-alvaradox/biogestor-backend/issues/49) · PB-09

## Flujo por petición

1. Sin credencial válida, cuenta Django inactiva o perfil inactivo: **401**.
2. Superusuario (`is_superuser`) con perfil activo: acceso completo.
3. Recursos exclusivos del administrador (roles, permisos, configuración y, desde S4-09,
   cuentas): **403** para cualquier otro perfil (`IsAdministrator`).
4. Resto: el rol debe estar activo y conceder `recurso.operación` (`HasRolePermission`).
   Si no, **403**.

Los permisos se leen de la base de datos en cada petición. Un cambio en los permisos de un
rol, en su estado o en el rol del perfil aplica en la siguiente petición con el mismo token.
La matriz en código de S3-03 desaparece.

## Recursos por endpoint

| Endpoint | Permiso |
| --- | --- |
| `/datasets/`, `/datasets/{id}/` | `datasets.<operación>` |
| `/datasets/{id}/versions/…` | `dataset_versions.<operación>` |
| `/models/`, `/models/{id}/` | `models.<operación>` |
| `/models/{id}/versions/…` | `model_versions.<operación>` |
| `GET /datasets/{id}/models/` | `datasets.view` y `model_versions.view` |
| `GET /catalogs/…` | Cualquier perfil activo (selectores) |
| `POST /catalogs/{category}/` | `catalogs.create_inline` |
| `GET /users/` (selector de responsables) | `datasets.create`, `datasets.update`, `models.create` o `models.update` |
| `/roles/`, `/permissions/`, `/settings/organization/`, `PATCH/DELETE /catalogs/…/{id}/` | Superusuario |

El selector de responsables devuelve `id` y `name` a los roles delegados. El superusuario
recibe también `email`, `role`, `dept` y `status`.

`GET`, `HEAD` y `OPTIONS` se comprueban como `view`; `POST`, `create`; `PUT` y `PATCH`,
`update`; `DELETE`, `delete`.

## Endpoints de roles y permisos

| Método | Ruta | Descripción |
| --- | --- | --- |
| GET | `/api/v1/permissions/` | Los 25 permisos asignables. |
| GET, POST | `/api/v1/roles/` | Lista y alta. `code` estable (2–30 caracteres `a-z0-9_`), `name` único. |
| GET, PATCH | `/api/v1/roles/{code}/` | `permissions` reemplaza el conjunto completo. `code` no cambia. |

`GET /api/v1/auth/me/` añade `is_superuser` y `permissions` (códigos efectivos) para los
guards y el menú de Angular (S4-07). DRF sigue siendo la autoridad.

## Verificación

```bash
docker compose run --rm backend python manage.py test apps.users
docker compose run --rm backend python manage.py matriz_permisos
```
