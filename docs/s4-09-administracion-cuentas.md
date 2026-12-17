# S4-09 · Administración de cuentas

[Issue #51](https://github.com/m-alvaradox/biogestor-backend/issues/51) · PB-16

La API usa el JWT de plataforma. La administración requiere una cuenta Django
con `is_superuser` y un perfil activo. El ID de la ruta sigue siendo el del perfil
de BioGestor para conservar las referencias de responsables y autores.

## Rutas

| Método y ruta bajo `/api/v1` | Resultado |
| --- | --- |
| `GET /users/` | Selector existente de perfiles activos. Los roles delegados con permiso para crear o editar datasets o modelos reciben `id` y `name`. El superusuario recibe también `email`, `role`, `dept` y `status`. |
| `GET /users/?scope=admin` | `200` con `{"items": [...]}`, incluidos perfiles inactivos o históricos sin cuenta. |
| `POST /users/` | `201` con la cuenta y su perfil. |
| `GET /users/{id}/` | `200` con una cuenta o un perfil histórico. |
| `PATCH /users/{id}/` | `200` con el perfil actualizado. Acepta `username`, `name`, `email`, `role` y `department_id`. |
| `POST /users/{id}/activate/` | `200`. Activa el perfil y su cuenta vinculada. |
| `POST /users/{id}/deactivate/` | `200`. Desactiva el perfil y su cuenta vinculada. |
| `POST /users/{id}/set-password/` | `204`. Recibe un objeto con `password` y establece la contraseña con los validadores de Django. |

El alta requiere `username`, `name`, `role` y `password`. La API comprueba el
`username` sin distinguir mayúsculas, igual que el inicio de sesión. `email` y
`department_id` son opcionales y admiten `null`. El estado inicial es `active`
por defecto y admite `inactive`. Para un perfil histórico sin cuenta, un
`PATCH` con `username` vincula una cuenta con contraseña inutilizable. Una
petición posterior a `set-password` completa la habilitación de credenciales.

La representación administrativa agrega `username`, `department_id`,
`is_superuser` y `last_login` a los campos del selector de superusuario.
El rol se envía como su código. Las nuevas asignaciones requieren un rol
activo y, si se especifica departamento, el UUID de una entrada activa de
categoría `department`. `is_superuser` es de solo lectura en la API.

## Estado e historial

Desactivar conserva el perfil, la cuenta y sus referencias en datasets, modelos
y versiones. La operación revoca los refresh vigentes que SimpleJWT registró
para la cuenta. Los JWT de acceso se rechazan mientras el perfil o la cuenta
está inactivo. Al cambiar la contraseña también se revocan los refresh
registrados. Los access emitidos antes de un cambio de contraseña conservan su
vencimiento habitual.

La API devuelve `409` al intentar desactivar el último superusuario activo.
Las operaciones administrativas se serializan en PostgreSQL para que dos
peticiones simultáneas no eliminen el último acceso utilizable. Las acciones
quedan registradas después del commit con el ID del actor, el ID del perfil
y el tipo de operación.

La migración `users.0005_account_profile_fields` permite correo nulo y añade
la FK de departamento. Enlaza las etiquetas previas si coinciden de forma
inequívoca con una entrada de catálogo. Conserva el texto histórico de
`dept`, incluso cuando la coincidencia es ambigua o no existe. Para volver
al esquema anterior después de crear perfiles sin correo, primero deben
completarse sus correos.

## Verificación

```bash
docker compose run --rm backend python manage.py makemigrations --check --dry-run
docker compose run --rm backend python manage.py migrate --noinput
docker compose run --rm backend python manage.py test apps.users.test_account_management apps.users.test_account_profile_migrations
docker compose run --rm backend python manage.py spectacular --file /tmp/biogestor-openapi.yaml --validate
```
