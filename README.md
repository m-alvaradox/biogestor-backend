# BioGestor Backend

API backend de BioGestor, desarrollado con Django y Django REST Framework. PostgreSQL es la base de datos de persistencia y Amazon S3 será el almacenamiento de los archivos de datasets cuando se implemente ese módulo.

## Stack inicial

- Python 3.13.
- Django 5.2.17.
- Django REST Framework 3.18.3.
- Simple JWT 5.5.1.
- PostgreSQL mediante Psycopg 3.
- Gunicorn 23.0.0.
- Configuración local desde variables de entorno.
- Pruebas con el test runner de Django, cobertura con Coverage.py y estilo con Ruff.

Django 5.2 es una versión LTS. Las versiones de dependencias están fijadas en requirements.txt para que las instalaciones del equipo sean reproducibles; se deben revisar actualizaciones de seguridad de forma periódica.

## Estructura del proyecto

```text
.
├── apps/
│   ├── audit/          # Auditoría funcional
│   ├── core/           # Funciones transversales y health checks
│   ├── datasets/       # Catálogo de datasets (modelo Dataset) y comando seed_data
│   ├── experiments/    # Experimentos y resultados
│   ├── integrations/   # Integración con BioDynamics
│   ├── ml_models/      # Modelos y versiones de ML
│   ├── observations/   # Comentarios y observaciones
│   ├── storage/        # Referencias y acceso a archivos
│   └── users/          # Usuarios según el diagrama de clases (modelo User)
├── config/             # Configuración Django, URLs, ASGI y WSGI
├── docs/               # Guías del equipo (datos semilla, permisos por rol)
├── .dockerignore       # Archivos excluidos de la imagen de Docker
├── .env.example        # Variables de ejemplo; no contiene secretos reales
├── Dockerfile          # Imagen del backend para desarrollo local
├── compose.yaml        # Backend y PostgreSQL para desarrollo local
├── manage.py
├── requirements.txt
└── requirements-dev.txt
```

Los módulos de dominio se dejan preparados como aplicaciones Django y sus modelos se implementan por tareas. Ya están implementados `users` (modelo `User`) y `datasets` (modelo `Dataset`), además de los endpoints transversales de comprobación de estado de la aplicación y de la base de datos. El resto de módulos se implementará en tareas posteriores.

## Requisitos previos

- Python 3.13.
- Docker Engine y Docker Compose, o una instalación local de PostgreSQL compatible.
- Git.

## Instalación y ejecución local

### 1. Clonar el repositorio

```bash
git clone https://github.com/m-alvaradox/biogestor-backend.git
cd biogestor-backend
git switch develop
```

No hace falta instalar Python ni PostgreSQL: el backend y la base de datos se ejecutan en contenedores con Docker.

### 2. Configurar el entorno

```bash
cp .env.example .env
```

En Windows PowerShell, copia el archivo con:

```powershell
Copy-Item .env.example .env
```

Edita .env y coloca una clave de desarrollo propia y una contraseña local para PostgreSQL. Para probar el login por HTTP en desarrollo local, configura `DJANGO_DEBUG=True` y `DJANGO_AUTH_COOKIE_SECURE=False`. Con `DJANGO_DEBUG=False`, usa HTTPS y `DJANGO_AUTH_COOKIE_SECURE=True`. Esta opción afecta tanto la cookie CSRF como la cookie refresh. El archivo .env se ignora desde Git y no debe subirse al repositorio.

### 3. Iniciar PostgreSQL y el backend

```bash
docker compose up --build -d
docker compose ps
```

La configuración expone PostgreSQL únicamente en la interfaz local, en el puerto indicado por POSTGRES_PORT (5432 por defecto). Dentro de Docker, el backend se conecta al servicio `db`: POSTGRES_HOST se sobrescribe a `db`, por lo que el valor de .env solo aplica si ejecutas Django fuera de Docker.

### 4. Validar y preparar la base de datos

```bash
docker compose exec backend python manage.py check
docker compose exec backend python manage.py migrate
docker compose exec backend python manage.py shell -c "from django.db import connection; connection.ensure_connection(); print('Conexión OK')"
```

Si se imprime `Conexión OK` y las migraciones se aplican, el backend se conecta correctamente a PostgreSQL. También puedes comprobarlo con `GET /api/v1/health/db/` (ver "Endpoints de estado").

El comando `migrate` se ejecuta de forma manual y no es necesario después de cada inicio de los contenedores. Debe ejecutarse:

- Al inicializar la base de datos por primera vez (por ejemplo, tras clonar el repositorio).
- Cuando existan nuevas migraciones pendientes, por ejemplo después de actualizar la rama con cambios que incluyan migraciones.

Django registra las migraciones ya aplicadas, por lo que volver a ejecutar `migrate` cuando no hay pendientes no modifica la base de datos.

Las migraciones incluyen las aplicaciones integradas de Django, `apps/core` (`0001_initial`, con el modelo técnico `IntegrationProbe` usado en las pruebas de integración), `apps/users` (`0001_initial`, tabla de usuarios) y `apps/datasets` (`0001_initial`, tabla de datasets). `datasets` depende de `users`, y Django las aplica en ese orden.

### 5. Acceder al backend

El backend queda disponible en http://127.0.0.1:8080/ con el servidor de desarrollo de Django (`compose.yaml` publica el puerto 8000 del contenedor en el 8080 local). No se debe usar runserver como servidor de producción.

Para ver los registros del backend o detener el entorno:

```bash
docker compose logs -f backend
docker compose down        # detiene los contenedores y conserva los datos
```

No uses `docker compose down -v` como solución general: elimina el volumen de PostgreSQL y todos sus datos.

## Datos semilla para desarrollo

El comando `seed_data` puebla la base local con usuarios, datasets, modelos de ML, sus versiones y los vínculos entre ellas. Los experimentos y las observaciones se siembran cuando existan sus modelos.

```bash
docker compose exec backend python manage.py migrate
docker compose exec backend python manage.py seed_data
```

- Es idempotente: ejecutarlo varias veces no genera duplicados.
- Solo se ejecuta con `DJANGO_DEBUG` activo; con `DEBUG=False` se niega, salvo que se use `--force`.
- No incluye credenciales ni datos reales: los correos son `@example.com` y las referencias S3 apuntan a `s3://biogestor-seed/`.

Detalle de los datos incluidos, verificación y cómo agregar entidades: [docs/SEED_DATA.md](docs/seed_data.md).

## Swagger UI y OpenAPI

- Swagger UI está en `/api/v1/docs/`.
- El esquema OpenAPI está en `/api/v1/schema/`. Usa `?format=json` para descargarlo en JSON.

Para probar una operación protegida desde Swagger UI, ejecuta primero `GET /api/v1/auth/csrf/`.
Luego ejecuta `POST /api/v1/auth/login/` con tus credenciales y el valor de `csrf_token` en la
cabecera `X-XSRF-TOKEN`. Pulsa **Authorize** y pega el campo `access`. El navegador administra
la cookie HttpOnly de renovación. Si el token CSRF cambia tras iniciar sesión, vuelve a solicitarlo
antes de renovar o cerrar sesión.

Swagger UI usa archivos estáticos locales. Con `DEBUG=False`, ejecuta
`python manage.py collectstatic --noinput` y sirve `STATIC_ROOT` mediante el servidor de archivos
estáticos del despliegue. Las operaciones de la API aplican los permisos de cada perfil.

## Endpoints de estado

### Estado de la aplicación

```http
GET /api/v1/health/
```

Respuesta esperada (HTTP 200):

```json
{
  "status": "ok",
  "service": "biogestor-backend"
}
```

Este endpoint solo comprueba que la aplicación HTTP está respondiendo. **No consulta PostgreSQL, a propósito**: el CI lo usa para verificar la imagen Docker sin base de datos.

### Estado de la base de datos

```http
GET /api/v1/health/db/
```

Ejecuta una consulta mínima (`SELECT 1`) contra PostgreSQL.

- **HTTP 200** si la base de datos responde.
- **HTTP 503 Service Unavailable** si no se puede conectar o consultar.

Aún no verifica S3 ni BioDynamics; esas comprobaciones se añadirán cuando se definan las necesidades de disponibilidad y despliegue.

### Ejemplos desde terminal

```bash
curl -i http://127.0.0.1:8080/api/v1/health/
curl -i http://127.0.0.1:8080/api/v1/health/db/
```

En Windows PowerShell usa `curl.exe` en lugar de `curl`.

Para ver el 503, detén la base con `docker compose stop db`, repite la petición y vuelve a iniciarla con `docker compose start db`.

Los métodos no admitidos en los endpoints de comprobación de estado reciben HTTP 405 Method Not Allowed.

## Catálogo de datasets

Asigna a `ACCESS_TOKEN` el valor del campo `access` devuelto por el [inicio de sesión](#inicio-de-sesión).

```bash
export ACCESS_TOKEN='<access_token>'
```

En Windows PowerShell, usa `$env:ACCESS_TOKEN = '<access_token>'` y ejecuta los ejemplos con `curl.exe`. Para los comandos de varias líneas, sustituye las barras invertidas de continuación por acentos graves de PowerShell.

```http
GET /api/v1/datasets/
Authorization: Bearer <access_token>

POST /api/v1/datasets/
Authorization: Bearer <access_token>

```

El método GET lista los datasets registrados en PostgreSQL, paginados y ordenados del más reciente al más antiguo. Requiere un access token JWT válido enviado mediante `Authorization: Bearer <access_token>` y un rol con permiso para la operación (ver [Permisos por rol](#permisos-por-rol)).

| Parámetro    | Descripción                                                                                                          |
| ------------- | --------------------------------------------------------------------------------------------------------------------- |
| `page`      | Número de página (por defecto 1). Una página inexistente responde 404.                                             |
| `page_size` | Resultados por página (por defecto 10, máximo 100).                                                                 |
| `search`    | Busca en nombre, descripción y especie, sin distinguir mayúsculas.                                                  |
| `type`      | `audio`, `image`, `video`, `csv`, `text` u `other`.                                                       |
| `status`    | `active`, `processing`, `archived` o `error`.                                                                 |
| `owner`     | Id del responsable.                                                                                                   |
| `ordering`  | `name`, `created_at`, `capture_date` o `type`; con `-` delante es descendente. Por defecto `-created_at`. |

Todos los parámetros son opcionales y se pueden combinar. Un valor no válido en `type`, `status` u `owner` responde HTTP 400 indicando el parámetro.

Respuesta (HTTP 200):

```json
{
  "count": 1,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": 1,
      "name": "Cantos de aves",
      "type": "audio",
      "status": "active",
      "owner": { "id": 3, "name": "Ana Pérez" },
      "created_at": "2026-10-20T15:30:00Z"
    }
  ]
}
```

`owner` es el usuario responsable (`id` y `name`) o `null` si el dataset no tiene uno.

```bash
curl -i -H "Authorization: Bearer $ACCESS_TOKEN" http://127.0.0.1:8080/api/v1/datasets/
curl -i -H "Authorization: Bearer $ACCESS_TOKEN" "http://127.0.0.1:8080/api/v1/datasets/?type=audio&ordering=name&page_size=5"
curl -i -H "Authorization: Bearer $ACCESS_TOKEN" "http://127.0.0.1:8080/api/v1/datasets/?search=camaron"
```

### Registro de dataset

```http
POST /api/v1/datasets/
Authorization: Bearer <access_token>

```

Registra un nuevo dataset en PostgreSQL mediante sus metadatos y la referencia a su almacenamiento existente. Este endpoint no sube archivos a S3.

**Campos de entrada:**

| Campo             | Obligatorio | Descripción                                                                   |
| ----------------- | ----------- | ------------------------------------------------------------------------------ |
| `name`          | Sí         | Nombre del dataset. Máximo 150 caracteres.                                    |
| `type`          | Sí         | `audio`, `image`, `video`, `csv`, `text` u `other`.                |
| `status`        | No          | `active`, `processing`, `archived` o `error`. Por defecto: `active`. |
| `owner`         | No          | ID de un usuario existente.                                                    |
| `description`   | No          | Descripción del dataset.                                                      |
| `species`       | No          | Especie asociada.                                                              |
| `farm`          | No          | Granja o camaronera.                                                           |
| `pool`          | No          | Piscina o estanque.                                                            |
| `capture_date`  | No          | Fecha de captura. No puede ser futura.                                         |
| `license`       | No          | Licencia del dataset.                                                          |
| `type_metadata` | No          | JSON con información específica del tipo.                                    |
| `storage`       | No          | Objeto con los datos de almacenamiento.                                        |

El objeto `storage` admite los siguientes campos:

- `s3_uri`: referencia al objeto o carpeta existente en S3. No puede duplicarse.
- `file_format`: formato del archivo.
- `size_bytes`: tamaño total en bytes.
- `file_count`: cantidad de archivos.

**Ejemplo de solicitud (JSON):**

```json
{
  "name": "Grabaciones de camarón",
  "type": "audio",
  "status": "active",
  "owner": 3,
  "description": "Grabaciones acústicas de camarón",
  "species": "Penaeus vannamei",
  "farm": "Camaronera Norte",
  "pool": "Piscina A-3",
  "capture_date": "2026-10-15",
  "type_metadata": {
    "sample_rate": 44100,
    "microphone": "Hidrofono"
  },
  "storage": {
    "s3_uri": "s3://biogestor-data/audio/batch-001/",
    "file_format": ".WAV",
    "size_bytes": 4700000,
    "file_count": 25
  }
}
```

**Respuesta exitosa (HTTP 201 Created):**

Devuelve el dataset registrado, incluyendo su identificador, fecha de creación, metadatos y almacenamiento.

**Respuestas de error:**

| Código HTTP        | Descripción                                                                                                 |
| ------------------- | ------------------------------------------------------------------------------------------------------------ |
| `400 Bad Request` | Datos inválidos, campos obligatorios ausentes, fecha futura, usuario inexistente o referencia S3 duplicada. |
| `401 Unauthorized` | Sin token, token inválido o vencido, o usuario inactivo.                                                  |
| `403 Forbidden`   | El rol del usuario no tiene permiso para crear datasets.                                                  |
| `404 Not Found`   | El registro está deshabilitado cuando `DEBUG=False`.                                                      |

**Restricción de seguridad:** el endpoint de escritura solo está habilitado en el entorno de desarrollo (`DEBUG=True`) y requiere autenticación JWT.

**Ejemplo de uso:**

```bash
curl -i -H "Authorization: Bearer $ACCESS_TOKEN" -X POST http://127.0.0.1:8080/api/v1/datasets/ \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Grabaciones de camarón",
    "type": "audio",
    "species": "Penaeus vannamei"
  }'
```

## Detalle de dataset

```http
GET /api/v1/datasets/<id>/
Authorization: Bearer <access_token>

PUT /api/v1/datasets/<id>/
Authorization: Bearer <access_token>

PATCH /api/v1/datasets/<id>/
Authorization: Bearer <access_token>

DELETE /api/v1/datasets/<id>/
Authorization: Bearer <access_token>

```

Permite consultar, actualizar y eliminar un dataset existente. Todos los métodos requieren un access token JWT válido.

- **GET:** devuelve los campos del catálogo, metadata y almacenamiento.
- **PUT:** reemplaza los datos editables del dataset. Requiere los campos obligatorios `name` y `type`.
- **PATCH:** permite actualizar parcialmente un dataset, modificando únicamente los campos enviados.
- **DELETE:** elimina el registro del dataset en PostgreSQL y responde HTTP 204 sin contenido.

Un identificador inexistente responde HTTP 404. Los datos inválidos responden HTTP 400.

Las operaciones PUT, PATCH y DELETE solamente están habilitadas cuando `DEBUG=True` y requieren autenticación JWT.

### Consultar dataset

**Respuesta (HTTP 200):**

```json
{
  "id": 5,
  "name": "Lote de audio de tilapia 001",
  "type": "audio",
  "status": "active",
  "owner": {
    "id": 2,
    "name": "Dra. Ana Lima"
  },
  "created_at": "2026-10-28T22:51:18.551016-05:00",
  "species": "Tilapia (Oreochromis niloticus)",
  "farm": "Aquamar Norte",
  "pool": "Piscina A-3",
  "capture_date": "2024-10-12",
  "type_metadata": {
    "microphone": "Hidrófono DolphinEar DE200",
    "sample_rate": 44100
  },
  "storage": {
    "s3_uri": "s3://biogestor-data/tilapia/audio/batch-001/",
    "file_format": ".WAV",
    "size_bytes": 4700000000,
    "file_count": 1247
  }
}
```

- `type_metadata` es un JSON libre con los datos propios del tipo (micrófono, frecuencia de muestreo, resolución, entre otros).
- `storage` agrupa la referencia al archivo en S3. `size_bytes` está expresado en bytes y `file_format` incluye el punto (por ejemplo, `.WAV`).
- Los campos opcionales sin valor se devuelven como `null`.
- `owner` representa al usuario responsable del dataset.

**Ejemplos de consulta:**

```bash
curl -i -H "Authorization: Bearer $ACCESS_TOKEN" http://127.0.0.1:8080/api/v1/datasets/1/

curl -i -H "Authorization: Bearer $ACCESS_TOKEN" http://127.0.0.1:8080/api/v1/datasets/999999/
```

### Actualizar dataset mediante PUT

PUT reemplaza los datos editables del dataset. Los campos obligatorios `name` y `type` deben incluirse en la solicitud.

**Ejemplo de solicitud:**

```bash
curl -i -H "Authorization: Bearer $ACCESS_TOKEN" -X PUT http://127.0.0.1:8080/api/v1/datasets/1/ \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Dataset actualizado",
    "type": "audio",
    "status": "active",
    "description": "Descripción actualizada",
    "species": "Penaeus vannamei"
  }'
```

**Respuesta exitosa:** HTTP 200 OK.

### Actualizar dataset mediante PATCH

PATCH permite modificar parcialmente un dataset. Los campos que no se envían conservan sus valores actuales.

**Ejemplo de solicitud:**

```bash
curl -i -H "Authorization: Bearer $ACCESS_TOKEN" -X PATCH http://127.0.0.1:8080/api/v1/datasets/1/ \
  -H "Content-Type: application/json" \
  -d '{
    "description": "Nueva descripción del dataset",
    "species": "Penaeus vannamei"
  }'
```

**Respuesta exitosa:** HTTP 200 OK.

### Eliminar dataset mediante DELETE

DELETE elimina el registro del dataset de PostgreSQL.

**Ejemplo de solicitud:**

```bash
curl -i -H "Authorization: Bearer $ACCESS_TOKEN" -X DELETE http://127.0.0.1:8080/api/v1/datasets/1/
```

**Respuesta exitosa:** HTTP 204 No Content.

La eliminación afecta únicamente al registro de PostgreSQL. No elimina los archivos almacenados en S3 ni sus objetos asociados.

### Validaciones y respuestas HTTP

| Código HTTP               | Descripción                                                                                              |
| -------------------------- | --------------------------------------------------------------------------------------------------------- |
| `200 OK`                 | Consulta o actualización exitosa.                                                                        |
| `204 No Content`         | Eliminación exitosa, sin contenido en la respuesta.                                                      |
| `400 Bad Request`        | Datos inválidos, campos obligatorios ausentes en PUT, fecha de captura futura o referencia S3 duplicada. |
| `401 Unauthorized`       | Sin token, token inválido o vencido, o usuario inactivo.                                                 |
| `403 Forbidden`          | El rol del usuario no tiene permiso para esa operación.                                                  |
| `404 Not Found`          | Dataset inexistente o modificación/eliminación deshabilitada cuando `DEBUG=False`.                    |
| `405 Method Not Allowed` | Método HTTP no permitido para el endpoint.                                                               |
| `409 Conflict`           | El dataset tiene versiones que lo referencian y no puede eliminarse.                                  |

### Consideraciones de seguridad

Las operaciones PUT, PATCH y DELETE están habilitadas exclusivamente en el entorno de desarrollo (`DEBUG=True`) y requieren autenticación JWT.

Además, cada operación se autoriza según el rol del usuario (ver [Permisos por rol](#permisos-por-rol)). Un usuario autenticado cuyo rol no tiene permiso recibe HTTP 403.

## Versiones de datasets

`DatasetVersion` registra una instantánea de un dataset existente. Tiene un UUID propio y un `version_number` positivo, único dentro del dataset. PostgreSQL protege el vínculo con el dataset y el perfil que registró la versión. Las versiones se registran y consultan como recursos inmutables.

En `.env`, configura `BIOGESTOR_DATASET_VERSION_S3_BUCKETS` con los buckets autorizados, separados por comas. Después aplica la migración y ejecuta las pruebas en una base PostgreSQL de desarrollo.

```bash
docker compose exec backend python manage.py migrate
docker compose exec backend python manage.py test apps.datasets.tests.test_versions
```

| Método | Ruta | Respuesta |
| --- | --- | --- |
| `POST` | `/api/v1/datasets/{dataset_id}/versions/` | `201` con la versión creada y `Location` con su ruta. |
| `GET` | `/api/v1/datasets/{dataset_id}/versions/` | `200` con `items` y `next_cursor`. |
| `GET` | `/api/v1/datasets/{dataset_id}/versions/{dataset_version_id}/` | `200` con el detalle de la versión. |

Las tres operaciones usan JWT Bearer y se autorizan según la [matriz de permisos por rol](#permisos-por-rol) (recurso `dataset_versions`). El registro requiere un perfil `administrator` activo y toma `created_by_id` del token; con otro rol responde `403`. La lista ordena de más reciente a más antigua. Usa `limit` entre 1 y 100 (20 por defecto) y pasa `next_cursor` como `cursor` en la página siguiente del mismo dataset.

El alta requiere `version_number`, `storage_uri` y `checksum`. `metadata` es un objeto JSON opcional con valor inicial `{}`. `storage_uri` identifica un objeto o manifiesto mediante `s3://<bucket>/<clave>`. La clave incluye un segmento `v<version_number>` antes del archivo. El publicador calcula `checksum` como SHA-256 de los bytes de ese objeto en hexadecimal minúsculo. El alta almacena y valida los metadatos sin descargar el objeto.

Ejemplo con el dataset `42` y valores de almacenamiento ficticios.

```json
{
  "version_number": 3,
  "storage_uri": "s3://biogestor-seed/datasets/42/v3/manifest.json",
  "checksum": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "metadata": {"file_count": 4}
}
```

Un `409` identifica un número de versión duplicado para ese dataset, un `422` indica datos de alta inválidos y un `404` indica que el recurso no existe bajo el padre solicitado. Los errores de las operaciones nuevas usan `application/problem+json`.

## Catálogo de modelos de ML

Todas las operaciones requieren un JWT Bearer y un perfil administrador activo.

| Método | Ruta | Respuesta exitosa |
| --- | --- | --- |
| `GET` | `/api/v1/models/` | `200` con `items` y `next_cursor`. |
| `POST` | `/api/v1/models/` | `201` con el modelo y la cabecera `Location`. |
| `GET` | `/api/v1/models/{model_id}/` | `200` con el modelo. |
| `PUT` | `/api/v1/models/{model_id}/` | `200` con los metadatos reemplazados. |
| `PATCH` | `/api/v1/models/{model_id}/` | `200` con los campos enviados actualizados. |
| `DELETE` | `/api/v1/models/{model_id}/` | `204` si el modelo no tiene versiones. |

La lista ordena por fecha de creación e identificador descendentes. Admite `limit` entre 1 y 100 (20 por defecto). Para avanzar, envía `next_cursor` como `cursor` en la siguiente petición.

Para crear el modelo, envía `slug`, `name` y `type`. El slug admite minúsculas ASCII, números y guiones entre bloques. El tipo puede ser `classification`, `regression`, `detection`, `segmentation` o `tracking`. Los campos `description`, `category` (`statistical` o `computational`) y `owner_id` (id de un perfil activo) son opcionales y admiten `null`. Los valores ausentes se omiten de la respuesta.

```json
{"slug": "clasificador-demo", "name": "Clasificador demo", "type": "classification"}
```

`PUT` requiere los mismos campos que `POST` y limpia los opcionales omitidos. `PATCH` conserva los campos omitidos. El UUID, el slug y la fecha de creación permanecen fijos.

La API devuelve `401` si falla la autenticación, `403` si el perfil carece de permiso, `404` si el UUID no existe y `422` por validación de campos. Un slug duplicado o el intento de borrar un modelo con versiones devuelve `409`. Los errores usan `application/problem+json`.

La procedencia se guarda mediante `ModelVersionDatasetVersion`. Cada vínculo une una versión del modelo con la versión exacta del dataset y registra su uso (`training`, `validation` o `test`). Al registrar una versión, PostgreSQL exige al menos un vínculo de entrenamiento en la misma transacción.

### Versiones de modelos

Todas las rutas requieren JWT Bearer y un perfil administrador activo.

| Método | Ruta | Respuesta exitosa |
| --- | --- | --- |
| `GET` | `/api/v1/models/{model_id}/versions/` | `200` con `items` y `next_cursor`. |
| `POST` | `/api/v1/models/{model_id}/versions/` | `201` con la versión registrada y la cabecera `Location`. |
| `GET` | `/api/v1/models/{model_id}/versions/{model_version_id}/` | `200` con la versión del modelo indicado. |

La lista ordena por fecha de creación e identificador descendentes. Admite `limit` entre 1 y 100 (20 por defecto) y `cursor` para continuar en el mismo modelo.

El alta requiere `version_number`, `artifact_uri`, `checksum` y `dataset_usages`. La URI debe identificar un objeto S3 en un bucket configurado en `BIOGESTOR_DATASET_VERSION_S3_BUCKETS`, la misma configuración usada por las versiones de datasets, e incluir el segmento `v<N>` antes del archivo, donde `N` es el número de versión. La API registra la referencia y el checksum SHA-256 suministrado sin descargar el objeto.

```json
{
  "version_number": 1,
  "artifact_uri": "s3://biogestor-seed/models/clasificador-demo/v1/model.bin",
  "checksum": "a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3a3",
  "dataset_usages": [
    {"dataset_version_id": "ab54e8e4-187a-4222-8222-e5bee2e3b5dc", "usage_type": "training"}
  ]
}
```

Sustituye el UUID del ejemplo por el de una versión de dataset registrada. Cada versión de dataset puede aparecer una vez en la petición y al menos un vínculo debe tener el uso `training`. La versión y sus vínculos se guardan en la misma transacción. Los campos de metadatos de una versión (`version_label`, `algorithm`, `status`, `metrics` y `parameters`) pertenecen a otra etapa del flujo y no se aceptan al registrar el artefacto.

La API devuelve `409` si el número ya existe para ese modelo, `422` si la referencia o los vínculos son inválidos y `404` si la versión solicitada no pertenece al modelo indicado.

### Modelos vinculados a un dataset

```http
GET /api/v1/datasets/{dataset_id}/models/
Authorization: Bearer <access_token>
```

Lista las versiones de modelo que usan alguna versión del dataset. Cada elemento incluye el modelo (`id`, `name`) y, en `dataset_usages`, solo los vínculos con versiones de ese dataset, ordenados por número de versión. Requiere JWT Bearer y un perfil administrador activo, igual que el catálogo de modelos.

La lista ordena por fecha de creación e identificador descendentes. Admite `limit` entre 1 y 100 (20 por defecto) y `cursor` para continuar en el mismo dataset. Un dataset sin vínculos devuelve `{"items": [], "next_cursor": null}`.

```json
{
  "items": [
    {
      "id": "6f1c2a4e-9b7d-4c1a-8e2f-3d5b7a9c1e0f",
      "version_number": 2,
      "version_label": "2.0.0",
      "status": "approved",
      "created_at": "2026-12-10T15:00:00Z",
      "model": {"id": "0b8e7f3a-2c4d-4e6f-8a1b-9c0d2e4f6a8b", "name": "Clasificador demo"},
      "dataset_usages": [
        {
          "dataset_version_id": "ab54e8e4-187a-4222-8222-e5bee2e3b5dc",
          "dataset_version_number": 3,
          "usage_type": "training"
        }
      ]
    }
  ],
  "next_cursor": null
}
```

La API devuelve `400` si `dataset_id` no es un entero positivo o la consulta es inválida, `401` sin JWT válido o con perfil inactivo, `403` si el perfil no es administrador y `404` si el dataset no existe. Los errores usan `application/problem+json`.


## Usuarios

```http
GET /api/v1/users/
Authorization: Bearer <access_token>

```

Lista los usuarios activos que pueden asignarse como investigador responsable de un dataset, ordenados por nombre y sin paginación. Requiere autenticación JWT y un rol con permiso sobre `users`: sin token responde 401 y con un rol sin permiso, 403. Los usuarios con `status = inactive` no aparecen y los métodos distintos de GET responden HTTP 405.

Respuesta (HTTP 200):

```json
[
  {
    "id": 2,
    "name": "Dra. Ana Lima",
    "email": "ana@example.com",
    "role": "administrator",
    "dept": "Acuicultura",
    "status": "active"
  },
  {
    "id": 3,
    "name": "Ing. Carlos Mora",
    "email": "carlos@example.com",
    "role": "administrator",
    "dept": "Investigación",
    "status": "active"
  }
]
```

Cada elemento incluye el correo (`email`), rol (`role`), departamento (`dept`) y estado (`status`) del usuario. En el catálogo y en el detalle de datasets, `owner` conserva su forma resumida (`id` y `name`). El `id` es el valor que recibe `owner` en `POST /api/v1/datasets/`.

```bash
curl -i -H "Authorization: Bearer $ACCESS_TOKEN" http://127.0.0.1:8080/api/v1/users/
```

## Modelos de dominio

### Dataset (`apps/datasets`)

Representa un conjunto de datos registrado en BioGestor. **BioGestor no sube ni copia archivos**: solo guarda la referencia a un objeto o carpeta que ya existe en S3, junto con su metadata.

| Campo                                                              | Tipo              | Obligatorio  | Regla                                                      |
| ------------------------------------------------------------------ | ----------------- | ------------ | ---------------------------------------------------------- |
| `name`                                                           | texto (150)       | sí          |                                                            |
| `type`                                                           | `DatasetType`   | sí          | audio, image, video, csv, text, other                      |
| `status`                                                         | `Status`        | no           | active (por defecto), processing, archived, error          |
| `owner`                                                          | → `users.User` | no           | no se puede borrar un usuario que tiene datasets           |
| `capture_date`                                                   | fecha             | no           | si se registra, no puede ser futura                        |
| `s3_uri`                                                         | texto (1024)      | no           | no se puede repetir la misma referencia                    |
| `farm`, `pool`, `species`, `license`, `description`      | texto             | no           |                                                            |
| `file_format`, `size_bytes`, `file_count`, `type_metadata` | varios            | no           | `type_metadata` guarda datos propios de cada tipo (JSON) |
| `created_at`, `updated_at`                                     | fecha y hora      | automáticos |                                                            |

La fecha de captura y la referencia única de S3 se validan con `full_clean()` y también como restricciones en PostgreSQL. Django no ejecuta `full_clean()` al llamar a `save()`, por lo que los formularios y la futura API deben llamarlo antes de guardar.

### User (`apps/users`)

Usuario según el diagrama de clases. Es un modelo de perfil de dominio asociado a una cuenta de autenticación de Django mediante `account`. La cuenta guarda las credenciales y el perfil contiene los datos funcionales expuestos por la API.

| Campo      | Tipo           | Obligatorio | Regla                                          |
| ---------- | -------------- | ----------- | ---------------------------------------------- |
| `name`   | texto (150)    | sí         |                                                |
| `email`  | correo         | sí         | único                                         |
| `role`   | `UserRole`   | no          | por ahora solo `administrator` (por defecto) |
| `dept`   | texto (100)    | no          |                                                |
| `status` | `UserStatus` | no          | active (por defecto), inactive                 |

## Autenticación de BioGestor

La plataforma utiliza autenticación JWT propia mediante Django REST Framework y Simple JWT.

El inicio de sesión se realiza mediante **nombre de usuario y contraseña**. El nombre de usuario no distingue mayúsculas y minúsculas; no puede contener `@` (aunque puede contener puntos) y se requiere que tanto la cuenta como el perfil estén activos.

### Configurar credenciales de desarrollo

Después de aplicar las migraciones y ejecutar `seed_data`, se pueden asignar credenciales a un usuario existente:

```bash
python manage.py set_user_password ana.lima@example.com --username analima
```

Si se utiliza Docker:

```bash
docker compose exec backend python manage.py set_user_password ana.lima@example.com --username analima
```

La contraseña se solicita de manera interactiva y se valida mediante los mecanismos de seguridad de Django.

El argumento `--username` es obligatorio al crear una cuenta; así se define explícitamente el nombre que se usará para iniciar sesión. Al actualizar la contraseña de una cuenta existente, es opcional y, si se omite, se conserva el nombre de usuario actual.

### Endpoints de autenticación

| Método | Endpoint                  | Descripción                               |
| ------- | ------------------------- | ------------------------------------------ |
| GET     | `/api/v1/auth/csrf/`    | Obtener la protección CSRF.               |
| POST    | `/api/v1/auth/login/`   | Iniciar sesión.                           |
| POST    | `/api/v1/auth/refresh/` | Renovar el access token.                   |
| POST    | `/api/v1/auth/logout/`  | Revocar el refresh token y cerrar sesión. |
| GET     | `/api/v1/auth/me/`      | Consultar el usuario autenticado.          |

Antes de realizar operaciones POST protegidas por CSRF, el frontend debe llamar a `GET /api/v1/auth/csrf/` y enviar el valor recibido en la cabecera `X-XSRF-TOKEN`.

### Inicio de sesión

```json
{
  "username": "analima",
  "password": "<contraseña>"
}
```

Una autenticación exitosa devuelve HTTP 200, el access token y los datos del usuario. El refresh token se almacena exclusivamente en una cookie HttpOnly.

Las credenciales incorrectas generan HTTP 401 y las solicitudes con campos obligatorios ausentes generan HTTP 400.

La búsqueda del nombre de usuario debe identificar un único perfil. Si varios nombres coinciden al ignorar mayúsculas y minúsculas, el backend rechaza el login con el mismo HTTP 401 y mensaje genérico que usa para credenciales incorrectas. Ante un nombre inexistente o ambiguo, Django calcula el hash de la contraseña recibida en una cuenta temporal en memoria. Ese cálculo reduce las diferencias de tiempo respecto a verificar la contraseña de una cuenta existente.

Ejemplo de uso manual en Windows PowerShell (copia el valor `csrf_token` de la primera respuesta):

```powershell
curl.exe -i http://127.0.0.1:8080/api/v1/auth/csrf/ -c csrf.cookies
curl.exe -i -X POST http://127.0.0.1:8080/api/v1/auth/login/ -b csrf.cookies -c auth.cookies -H "Content-Type: application/json" -H "X-XSRF-TOKEN: <valor_csrf>" -d '{"username":"analima","password":"<contraseña>"}'
```

El navegador recibe automáticamente las cookies de la API. Para aplicaciones Angular, la cookie `XSRF-TOKEN` y la cabecera `X-XSRF-TOKEN` siguen la configuración predeterminada de HttpClient.

### Consultar el usuario autenticado

Envía el campo `access` de la respuesta del login en la cabecera `Authorization`.

```bash
curl -i -H "Authorization: Bearer $ACCESS_TOKEN" http://127.0.0.1:8080/api/v1/auth/me/
```

### Límite de solicitudes de login

`POST /api/v1/auth/login/` admite **5 solicitudes por minuto por IP**, incluidas las exitosas y las fallidas. Al superar el límite dentro de la ventana, Django REST Framework responde **HTTP 429 Too Many Requests**. El cliente puede volver a intentar cuando haya cupo en la ventana.

- El historial de solicitudes se guarda en la caché predeterminada de Django. Con la caché local en memoria, cada proceso lleva su propio historial y lo pierde al reiniciar. Una caché compartida, como Redis, permite compartirlo entre procesos y réplicas. Como las actualizaciones de DRF no son atómicas, bajo concurrencia pueden admitirse solicitudes por encima del límite.
- Con `REST_FRAMEWORK["NUM_PROXIES"] = 0`, DRF toma la IP de la conexión directa (`REMOTE_ADDR`) e ignora `X-Forwarded-For`. Detrás de un proxy inverso, varios clientes pueden compartir el límite de la IP del proxy. Los clientes que salen por una misma IP pública también comparten el límite.
- Si el despliegue necesita identificar clientes detrás de proxies, ajusta `NUM_PROXIES` a la cadena real de proxies de confianza. Configura el proxy de entrada para descartar las cabeceras de reenvío del cliente y generar las cabeceras confiables. Limita el acceso directo al backend según esa topología.

### Seguridad

- Access token con duración de 15 minutos.
- Refresh token con duración de 24 horas.
- Rotación y blacklist de refresh tokens.
- Cookie de refresh `biogestor_refresh`.
- Cookie CSRF `XSRF-TOKEN`.
- Cabecera CSRF `X-XSRF-TOKEN`.
- Autenticación de recursos protegidos mediante `Authorization: Bearer <access_token>`.
- Protección CSRF obligatoria para login, refresh y logout.
- HTTPS y cookies CSRF y refresh con el atributo `Secure` cuando `DEBUG=False`. Django rechaza al arrancar la combinación `DEBUG=False` y `DJANGO_AUTH_COOKIE_SECURE=False` mediante `ImproperlyConfigured`.
- Access y refresh tokens emitidos con el claim de tipo incluido por Simple JWT.

El cierre de sesión revoca el refresh token y elimina su cookie. Los access tokens emitidos previamente conservan su validez hasta expirar.

### Pruebas de autenticación

```bash
python manage.py test apps.users.test_auth
```

Para verificar la cobertura:

```bash
coverage run manage.py test
coverage report --fail-under=70
```

## Permisos por rol

Todos los endpoints de datasets, versiones de dataset y usuarios exigen autenticación JWT y, además, que el rol del usuario permita la operación solicitada. La matriz está en `apps/users/permissions.py` (`PERMISSION_MATRIX`) y la aplica la clase `HasRolePermission`.

Cada método HTTP se traduce a una operación: **Ver** (GET, HEAD, OPTIONS), **Crear** (POST), **Editar** (PUT, PATCH) y **Eliminar** (DELETE).

| Rol | Recurso | Ver | Crear | Editar | Eliminar |
| --- | --- | --- | --- | --- | --- |
| `administrator` | `datasets` | Sí | Sí | Sí | Sí |
| `administrator` | `dataset_versions` | Sí | Sí | Sí | Sí |
| `administrator` | `users` | Sí | Sí | Sí | Sí |
| Rol sin entrada en la matriz | Todos | No | No | No | No |

Por decisión del PO, `administrator` es el único rol definido. Un rol sin entrada en la matriz no puede realizar ninguna operación (denegación por defecto). Si un endpoint no implementa una operación, responde 405 aunque el rol la tenga permitida.

| Situación | Respuesta |
| --- | --- |
| Sin token, token mal formado o expirado | `401` con `WWW-Authenticate: Bearer` |
| Cuenta sin usuario de plataforma o usuario inactivo | `401` |
| Usuario activo cuyo rol no permite la operación | `403` |
| Rol sin permiso que consulta un recurso inexistente | `403` (no revela si existe) |

`GET /api/v1/auth/me/` queda fuera de la matriz: cualquier usuario autenticado y activo puede consultar su propio perfil.

Para agregar un rol:

1. Añádelo a `User.UserRole` y genera la migración.
2. Dale una entrada en `PERMISSION_MATRIX` con las operaciones permitidas por recurso.
3. Para un recurso nuevo, define su nombre en `Resource` y en la vista usa `permission_classes = [IsAuthenticated, HasRolePermission]` y `permission_resource`.

Pruebas automáticas de permisos (acceso permitido y denegado por rol y operación):

```bash
docker compose exec backend python manage.py test apps.users.test_permissions -v 2
```

El resultado esperado termina en `OK`.

### Matriz de pruebas de permisos

El comando `matriz_permisos` hace peticiones reales a la API con cada tipo de usuario (sin token, token inválido o vencido, usuario inactivo, administrador, rol sin permisos y rol de solo lectura) y compara el código HTTP obtenido con el esperado:

```bash
docker compose exec backend python manage.py matriz_permisos
```

Muestra la tabla en la terminal (ID, rol, petición, esperado, obtenido y resultado) y la guarda en `docs/matriz_pruebas_permisos.md`. Con `--salida <carpeta>` se guarda en otra carpeta. Cada ejecución crea una base PostgreSQL con un nombre único, aplica las migraciones y elimina esa base al terminar. Si el nombre ya existe, el comando aborta. La cuenta de PostgreSQL necesita permiso para crear bases. Si algún caso no da el código esperado, el comando termina con error.

Consulta los resultados en [la matriz de pruebas de permisos](docs/matriz_pruebas_permisos.md).

## Pruebas y calidad

```bash
docker compose exec backend python manage.py test
docker compose exec backend python manage.py matriz_permisos
docker compose exec backend coverage run manage.py test
docker compose exec backend coverage report --fail-under=70
docker compose exec backend ruff check .
docker compose exec backend ruff format --check .
```

Las pruebas de los health checks no requieren que PostgreSQL esté disponible (la caída de la base se simula); ejecutar migraciones sí requiere una base de datos activa. Las pruebas de `users` y `datasets` usan la base temporal que crea el test runner de Django.

## Integración continua

El flujo `.github/workflows/ci.yml` se ejecuta con GitHub Actions en cada Pull Request y push hacia `develop` o `main`, y también puede lanzarse manualmente desde la pestaña Actions (`workflow_dispatch`). Tiene dos jobs:

1. **Instalación, verificación y pruebas** (con un servicio PostgreSQL 17):
   - Instala las dependencias de `requirements-dev.txt` con Python 3.13 (versión tomada de `.python-version`).
   - Ejecuta `ruff check` y `ruff format --check`.
   - Compila las fuentes con `python -m compileall`.
   - Ejecuta `python manage.py check` y verifica que no falten migraciones (`makemigrations --check --dry-run`).
   - Aplica las migraciones sobre una base de datos PostgreSQL limpia.
   - Ejecuta las pruebas con Coverage.py y exige una cobertura mínima del 70 %.
2. **Compilación de imagen Docker** (solo si el job anterior pasa):
   - Construye la imagen a partir del `Dockerfile`.
   - Ejecuta `python manage.py check` dentro de la imagen.
   - Levanta el backend con Gunicorn, sin base de datos, y comprueba que `GET /api/v1/health/` responda.

Las credenciales del workflow son exclusivas de CI y no se deben reutilizar en otros entornos. Se recomienda configurar ambos jobs como comprobaciones obligatorias en la protección de las ramas `develop` y `main`.

## Variables de entorno

| Variable                  | Propósito                                                                                                                                              |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| DJANGO_SECRET_KEY         | Clave criptográfica de Django; no reutilizar la clave de ejemplo en producción.                                                                       |
| DJANGO_DEBUG              | Activa o desactiva el modo de depuración.                                                                                                              |
| DJANGO_ALLOWED_HOSTS      | Lista de hosts permitidos, separados por comas.                                                                                                         |
| POSTGRES_DB               | Nombre de la base de datos.                                                                                                                             |
| POSTGRES_USER             | Usuario de PostgreSQL.                                                                                                                                  |
| POSTGRES_PASSWORD         | Contraseña local de PostgreSQL.                                                                                                                        |
| POSTGRES_HOST             | Host de PostgreSQL desde el proceso Django.                                                                                                             |
| POSTGRES_PORT             | Puerto de PostgreSQL.                                                                                                                                   |
| BIOGESTOR_DATASET_VERSION_S3_BUCKETS | Buckets autorizados para versiones, separados por comas. Se requiere al menos uno para registrar por API. |
| BIOGESTOR_PROBLEM_TYPE_BASE_URL | Base HTTPS de la documentación de tipos de error, incluida la ruta `/problems`. |
| DJANGO_AUTH_COOKIE_SECURE | Activa `Secure` en las cookies CSRF y refresh. El valor predeterminado es `True`. El ejemplo usa `False` para desarrollo local por HTTP con `DJANGO_DEBUG=True`. Con `DJANGO_DEBUG=False` debe ser `True` y se debe usar HTTPS. |

En un entorno que no sea de desarrollo debe configurarse una clave segura, deshabilitar DJANGO_DEBUG, ajustar los hosts permitidos y activar `DJANGO_AUTH_COOKIE_SECURE=True`.

## Alcance actual

Incluye el proyecto Django, la estructura modular base, variables de entorno de ejemplo, configuración de PostgreSQL, endpoints de estado de la aplicación y de la base de datos, los modelos de dominio `User`, `Dataset` y `DatasetVersion` con sus migraciones, los endpoints autenticados de catálogo y versionamiento de datasets, el CRUD del catálogo de modelos de ML, la lista autenticada de usuarios activos, autenticación JWT con cookie HttpOnly de refresh, protección CSRF, el comando `seed_data` de datos semilla de desarrollo, pruebas automatizadas y documentación de ejecución.

Quedan pendientes el resto de modelos de dominio, los roles adicionales al administrador, la transferencia de archivos a S3, el contrato de ingesta de BioDynamics y el despliegue de producción.
