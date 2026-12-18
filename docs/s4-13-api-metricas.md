# S4-13 · API de definiciones de métricas por modelo

[Issue #55](https://github.com/m-alvaradox/biogestor-backend/issues/55) · PB-12

Todas las rutas requieren JWT de acceso y un perfil activo. Cada operación requiere el permiso correspondiente o acceso de superusuario.

| Método | Ruta bajo `/api/v1` | Permiso | Resultado |
| --- | --- | --- | --- |
| GET | `/models/{model_id}/metrics/` | `metric_definitions.view` | 200 con `{"items": [...]}`, ordenado por clave. Por defecto muestra las activas. Con `include_inactive=true` incluye las históricas. |
| POST | `/models/{model_id}/metrics/` | `metric_definitions.create` | 201 con la definición y su URL en `Location`. |
| GET | `/models/{model_id}/metrics/{metric_id}/` | `metric_definitions.view` | 200 con la definición, incluso si está inactiva. |
| PATCH | `/models/{model_id}/metrics/{metric_id}/` | `metric_definitions.update` | 200 con la definición actualizada. |
| DELETE | `/models/{model_id}/metrics/{metric_id}/` | `metric_definitions.delete` | 204 si la definición carece de referencias. |

Los identificadores de ruta son UUID canónicos. La consulta de un UUID de métrica bajo otro modelo devuelve 404. La unidad se envía como `unit_id` y la respuesta incluye `unit_name` para mostrar la etiqueta de catálogo, incluso si se desactiva.

## Ejemplos para S4-14 y S4-20

Alta de una métrica numérica sin unidad:

```json
{"key":"accuracy","name":"Exactitud","data_type":"decimal","unit_id":null,"is_required":true,"optimization_direction":"maximize"}
```

La clave admite letras ASCII, dígitos, guion bajo, guion y punto. Comienza por letra, dígito o guion bajo. La unicidad se aplica por modelo y distingue mayúsculas. Los tipos son `integer`, `decimal`, `string` y `boolean`. Las nuevas unidades deben pertenecer a la categoría activa `metric_unit`. Para desactivar una definición se envía `{"is_active":false}`.

| Solicitud | Resultado |
| --- | --- |
| Repetir el alta de `accuracy` en el mismo modelo | 409. |
| Enviar `{"data_type":"array"}` por PATCH | 422 y error de campo `/data_type`. |
| Asignar la UUID de un departamento como `unit_id` | 422 y error de campo `/unit_id`. |
| Enviar `{"unit_id":null}` a una métrica en uso con unidad | 409. |
| Cambiar el nombre de presentación o desactivar una métrica en uso | 200. Se conserva la definición y sus resultados. |

Un valor experimental o una clave presente en el JSON histórico de una versión protege la definición contra cambios de clave, tipo o unidad y contra borrado físico. Los conflictos y las validaciones usan `application/problem+json`.

S4-20 utiliza la clave de la definición y su tipo para interpretar el valor recibido. Por ejemplo, `{"accuracy":0.92}` respeta el tipo `decimal` de la definición de ejemplo. `{"accuracy":"0.92"}` incluye texto donde se espera un número. Para consultar este contrato en Swagger se requiere la configuración de documentación del backend.
